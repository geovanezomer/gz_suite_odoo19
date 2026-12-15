# -*- coding: utf-8 -*-
"""GZ Sign — o que sustenta a assinatura numa disputa.

Não é o desenho: é a trilha. Token único por signatário, IP de cada
ato, e o hash do documento conferido a cada assinatura.
"""
import base64

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_sign")
class TestGzSign(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Request = cls.env["gz.sign.request"]
        cls.Signer = cls.env["gz.sign.signer"]

    def _pedido(self, conteudo=b"%PDF-1.4 documento", signatarios=1):
        return self.Request.create({
            "documento": base64.b64encode(conteudo),
            "documento_nome": "contrato.pdf",
            "assunto": "Teste",
            "signatario_ids": [
                (0, 0, {"nome": "Signatário %s" % i,
                        "email": "s%s@teste.com" % i})
                for i in range(signatarios)],
        })

    # ── Token ────────────────────────────────────────────────────────

    def test_token_e_guardado_como_hash(self):
        """**Vazamento do banco não pode entregar a capacidade de assinar.**

        Mesmo padrão do token de sessão do paciente.
        """
        pedido = self._pedido()
        pedido.action_enviar()
        signatario = pedido.signatario_ids[0]
        self.assertTrue(signatario.token_hash)
        self.assertEqual(len(signatario.token_hash), 64,
                         "SHA-256 em hex tem 64 caracteres")

    def test_token_encontra_o_signatario_certo(self):
        pedido = self._pedido(signatarios=2)
        pedido.action_enviar()
        # `_gz_gerar_token` devolve o valor em claro UMA vez.
        token = pedido.signatario_ids[1]._gz_gerar_token()
        achado = self.Signer._gz_por_token(token)
        self.assertEqual(achado, pedido.signatario_ids[1])

    def test_token_de_um_nao_vale_para_outro(self):
        """Com link único, quem o recebe assina por todos.

        O token por signatário é o que liga o ato a uma pessoa.
        """
        pedido = self._pedido(signatarios=2)
        pedido.action_enviar()
        t1 = pedido.signatario_ids[0]._gz_gerar_token()
        self.assertNotEqual(
            self.Signer._gz_por_token(t1), pedido.signatario_ids[1])

    def test_token_inexistente_devolve_vazio(self):
        self.assertFalse(self.Signer._gz_por_token("inventado"))
        self.assertFalse(self.Signer._gz_por_token(""))
        self.assertFalse(self.Signer._gz_por_token(None))

    # ── Hash do documento ────────────────────────────────────────────

    def test_hash_e_calculado_no_envio(self):
        pedido = self._pedido()
        self.assertFalse(pedido.documento_hash)
        pedido.action_enviar()
        self.assertEqual(len(pedido.documento_hash), 64)

    def test_documento_alterado_bloqueia_a_assinatura(self):
        """**A prova de que o assinado é o que foi enviado.**

        Sem isto, alguém trocaria o PDF depois de assinado e a
        assinatura passaria a valer para um documento que o signatário
        nunca viu.
        """
        pedido = self._pedido()
        pedido.action_enviar()
        # O write do pedido recusa trocar o documento depois do envio
        # (26/09/2026): a adulteração simulada vai direto ao anexo.
        anexo = self.env["ir.attachment"].sudo().search([
            ("res_model", "=", "gz.sign.request"), ("res_id", "=", pedido.id),
            ("res_field", "=", "documento")], limit=1)
        self.assertTrue(anexo, "o documento vive num anexo")
        anexo.write({"datas": base64.b64encode(b"%PDF outro conteudo")})
        pedido.invalidate_recordset(["documento"])
        pode, motivo = pedido.signatario_ids[0]._gz_link_valido()
        self.assertFalse(pode)
        self.assertIn("alterado", motivo.lower())

    def test_pedido_sem_hash_nao_e_bloqueado(self):
        """Pedido anterior a esta verificação não pode ser invalidado."""
        pedido = self._pedido()
        pedido.sudo().write({"state": "enviado", "documento_hash": False})
        self.assertTrue(pedido._gz_documento_intacto())

    # ── Ciclo ────────────────────────────────────────────────────────

    def test_enviar_sem_signatario_e_recusado(self):
        pedido = self.Request.create({
            "documento": base64.b64encode(b"%PDF"),
            "documento_nome": "x.pdf",
        })
        with self.assertRaises(UserError):
            pedido.action_enviar()

    def test_signatario_sem_contato_e_recusado(self):
        """Sem e-mail nem telefone não há como entregar o link."""
        pedido = self.Request.create({
            "documento": base64.b64encode(b"%PDF"),
            "documento_nome": "x.pdf",
            "signatario_ids": [(0, 0, {"nome": "Sem contato"})],
        })
        with self.assertRaises(UserError) as ctx:
            pedido.action_enviar()
        self.assertIn("Sem contato", str(ctx.exception))

    def test_ultimo_a_assinar_fecha_o_pedido(self):
        pedido = self._pedido(signatarios=2)
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_assinatura(
            aceite="Fulano", ip="1.2.3.4")
        self.assertEqual(pedido.state, "enviado",
                         "com um pendente, o pedido continua aberto")
        pedido.signatario_ids[1]._gz_registrar_assinatura(
            aceite="Beltrano", ip="1.2.3.5")
        self.assertEqual(pedido.state, "assinado")

    def test_uma_recusa_recusa_o_pedido(self):
        pedido = self._pedido(signatarios=2)
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_assinatura(aceite="Fulano")
        pedido.signatario_ids[1]._gz_registrar_recusa("Valor divergente")
        self.assertEqual(pedido.state, "recusado")

    def test_assinado_nao_pode_ser_cancelado(self):
        """Cancelar apagaria uma assinatura que existe."""
        pedido = self._pedido()
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_assinatura(aceite="Fulano")
        with self.assertRaises(UserError):
            pedido.action_cancelar()

    # ── Trilha ───────────────────────────────────────────────────────

    def test_cada_ato_vira_log(self):
        pedido = self._pedido()
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_assinatura(
            aceite="Fulano", ip="200.1.2.3")
        acoes = pedido.log_ids.mapped("acao")
        for esperada in ("enviado", "assinado", "concluido"):
            self.assertIn(esperada, acoes)

    def test_log_guarda_o_ip(self):
        """IP não identifica sozinho, mas corrobora.

        Assinatura de outro estado num contrato que o signatário jura
        nunca ter visto pede explicação.
        """
        pedido = self._pedido()
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_assinatura(
            aceite="Fulano", ip="200.1.2.3")
        log = pedido.log_ids.filtered(lambda l: l.acao == "assinado")
        self.assertEqual(log.ip, "200.1.2.3")

    def test_recusa_exige_motivo_no_log(self):
        pedido = self._pedido()
        pedido.action_enviar()
        pedido.signatario_ids[0]._gz_registrar_recusa("Valor errado")
        log = pedido.log_ids.filtered(lambda l: l.acao == "recusado")
        self.assertIn("Valor errado", log[0].notas)

    # ── Mixin ────────────────────────────────────────────────────────

    def test_fatura_NAO_ganha_botao_proprio(self):
        """**A decisão de ter um sistema só.**

        O Odoo já assina pedido pelo portal. Um segundo botão na fatura
        criou duas telas para o mesmo ato — e o teste falha se alguém
        reintroduzir o mixin ali.
        """
        self.assertNotIn(
            "gz_sign_state", self.env["account.move"]._fields,
            "a fatura não deve ganhar botão próprio: o caminho da "
            "assinatura de venda é o portal nativo")

    def test_metodo_de_trilha_nativa_existe_mas_nao_esta_ligado(self):
        """O que este teste realmente afirma — e o que ele NÃO afirma.

        A versão anterior chamava-se `test_pedido_de_venda_ganha_a_trilha`
        e conferia só `hasattr`. Ficava verde enquanto o recurso não
        existia: NADA chama `_gz_sign_registrar_nativa`, e o manifesto
        afirmava que a trilha era acrescentada à assinatura nativa.

        Teste verde sobre funcionalidade inexistente é pior que ausência
        de teste, porque quem lê a suíte para de procurar.

        O nome e a asserção agora dizem a verdade: o método existe e está
        DESLIGADO. Quando for ligado, este teste vira o de integração —
        assinar pelo portal e conferir que o `gz.sign.request` nasce.
        """
        self.assertTrue(hasattr(
            self.env["sale.order"], "_gz_sign_registrar_nativa"),
            "O método precisa continuar existindo para quem o chamar "
            "por automação.")
        # Nenhum controller o chama: se alguém ligar, este assert cai e
        # obriga a transformar o teste no de integração de verdade.
        fonte = ""
        try:
            import inspect
            from odoo.addons.gz_sign.controllers import main as controlador
            fonte = inspect.getsource(controlador)
        except Exception:  # pragma: no cover
            self.skipTest("Não foi possível ler o controller.")
        chamadas = [linha for linha in fonte.splitlines()
                    if "_gz_sign_registrar_nativa(" in linha
                    and not linha.strip().startswith("#")]
        self.assertFalse(
            chamadas,
            "Alguém ligou a trilha nativa. Transforme este teste no de "
            "integração: assinar pelo portal e conferir que o "
            "gz.sign.request nasce com `documento` e `documento_hash` do "
            "MESMO artefato — hoje seriam um PNG e o hash de um PDF.")

    def test_employee_herda_o_mixin(self):
        """`hr.contract` NÃO existe nesta base — conferido.

        Saiu do core na v19; o que resta é `hr.contract.type` como
        classificação. O empregado é o registro ao qual o contrato
        pertence.
        """
        self.assertNotIn("hr.contract", self.env)
        self.assertIn("gz_sign_state", self.env["hr.employee"]._fields)

    def test_consentimento_herda_o_mixin(self):
        if "gz.clinica.consentimento" not in self.env:
            self.skipTest("gz_clinica ausente")
        if "gz_sign_state" not in self.env["gz.clinica.consentimento"]._fields:
            self.skipTest("ponte gz_clinica x gz_sign não instalada nesta base")
        self.assertIn(
            "gz_sign_state",
            self.env["gz.clinica.consentimento"]._fields)

    def test_documento_ausente_recusa_com_mensagem_util(self):
        """"Não há documento" precisa dizer o que fazer."""
        empregado = self.env["hr.employee"].create({"name": "Sem Contrato"})
        with self.assertRaises(UserError) as ctx:
            empregado.action_gz_sign_enviar()
        self.assertIn("anexe", str(ctx.exception).lower())


@tagged("post_install", "-at_install", "gz_sign_mixin")
class TestMixinComputes(TransactionCase):
    """Os três campos de acompanhamento saem de UMA busca.

    **O aviso que motivou.** A primeira versão tinha `gz_sign_state`
    dependendo de `gz_sign_request_ids.state`, e o Odoo avisou que o
    One2many computado precisava ser `searchable` — sem isso, o ORM não
    descobre quais registros recalcular quando um pedido muda, e o
    estado fica desatualizado.
    """

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.empregado = self.env["hr.employee"].create(
            {"name": "Empregado Mixin"})

    def _pedido(self, state="rascunho"):
        return self.env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF"),
            "documento_nome": "c.pdf",
            "res_model": "hr.employee",
            "res_id": self.empregado.id,
            "state": state,
        })

    def test_sem_pedido_o_estado_e_nenhum(self):
        self.assertEqual(self.empregado.gz_sign_state, "nenhum")
        self.assertEqual(self.empregado.gz_sign_count, 0)

    def test_conta_os_pedidos_do_registro(self):
        """**O agrupamento que o `__iadd__` quebrava.**

        `setdefault(k, recordset).__iadd__(x)` descarta o resultado em
        silêncio — recordset é imutável, e `+=` devolve um novo objeto
        que ninguém guarda. O contador vinha ZERO com pedidos
        existindo.
        """
        self._pedido()
        self._pedido()
        self.empregado.invalidate_recordset()
        self.assertEqual(self.empregado.gz_sign_count, 2)
        self.assertEqual(len(self.empregado.gz_sign_request_ids), 2)

    def test_um_assinado_basta(self):
        """Pedido cancelado depois não apaga a assinatura que existe."""
        self._pedido(state="cancelado")
        self._pedido(state="assinado")
        self.empregado.invalidate_recordset()
        self.assertEqual(self.empregado.gz_sign_state, "assinado")

    def test_nao_mistura_registros(self):
        """Buscar em lote não pode atribuir o pedido de um a outro."""
        outro = self.env["hr.employee"].create({"name": "Outro Mixin"})
        self._pedido()
        self.empregado.invalidate_recordset()
        outro.invalidate_recordset()
        self.assertEqual(self.empregado.gz_sign_count, 1)
        self.assertEqual(outro.gz_sign_count, 0)

    def test_uma_busca_para_a_lista_toda(self):
        """Uma consulta por linha deixaria a lista lenta com 30 pessoas.

        O compute recebe o recordset inteiro; buscar por registro seria
        N+1 — defeito que o auditor sinaliza.
        """
        import inspect
        from odoo.addons.gz_sign.models.gz_sign_mixin import GzSignMixin
        fonte = inspect.getsource(GzSignMixin._compute_gz_sign_dados)
        self.assertIn('("res_id", "in", self.ids)', fonte,
                      "a busca precisa ser em lote, não por registro")


@tagged("post_install", "-at_install", "gz_sign")
class TestServicoGenerico(TransactionCase):
    """Assinar qualquer registro sem herança e sem dependência.

    07/09/2026: o `gz_clinica_sign` existia só para fazer o `_inherit`
    do mixin no termo de consentimento — e isso obrigava um dos dois
    módulos a depender do outro. A clínica é o módulo que precisa
    poder ficar de fora: nem toda empresa é clínica, mas toda empresa
    assina contrato.
    """

    def test_assina_modelo_que_nao_herda_o_mixin(self):
        """res.partner não herda gz.sign.mixin — e assina mesmo assim."""
        parceiro = self.env["res.partner"].create({
            "name": "Assinante Avulso",
            "email": "avulso@test.local"})
        self.assertNotIn("gz_sign_state", parceiro._fields,
                         "res.partner não deve herdar o mixin")
        Servico = self.env["gz.sign.servico"]
        # Sem documento, recusa com mensagem clara (não estoura).
        with self.assertRaises(UserError):
            Servico.gz_preparar(parceiro)

    def test_ganchos_opcionais_tem_padrao(self):
        """Modelo sem os ganchos usa o parceiro óbvio do registro."""
        parceiro = self.env["res.partner"].create({
            "name": "Cliente", "email": "c@test.local"})
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": parceiro.id})
        assinantes = self.env["gz.sign.servico"]._signatarios(fatura)
        self.assertTrue(assinantes, "Devia achar o partner_id")
        self.assertEqual(assinantes[0]["partner_id"], parceiro.id)

    def test_situacao_sem_pedido(self):
        parceiro = self.env["res.partner"].create({"name": "Sem pedido"})
        self.assertEqual(
            self.env["gz.sign.servico"].gz_situacao(parceiro), "nenhum")

    def test_mixin_delega_ao_servico(self):
        """Um caminho, duas portas: o mixin não reimplementa nada."""
        import inspect
        from odoo.addons.gz_sign.models.gz_sign_mixin import GzSignMixin
        fonte = inspect.getsource(GzSignMixin.action_gz_sign_enviar)
        self.assertIn("gz.sign.servico", fonte,
                      "O mixin tem de delegar, não duplicar")
        self.assertNotIn("gz.sign.request", fonte,
                         "Criar o pedido é trabalho do serviço")

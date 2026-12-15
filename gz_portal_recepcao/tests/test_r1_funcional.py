# -*- coding: utf-8 -*-
"""O que a recepcionista vê (R1, somente leitura): busca, ficha mascarada, gaveta mascarada (com a
nota dela contando como pessoa), foto com registro de acesso e teto, NOVO e Resolvidos."""
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import plaintext2html

from .comum import AREA, CenarioRecepcao

NOTA_COM_DADOS = ("Ligou e disse que traz a conta. CPF 529.982.247-25, celular (48) 99187-6768, "
                  "e-mail fulana.silva@exemplo.com")


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1Funcional(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self.cad = self.dados[self.u1.id]["conferir_cadastro"]
        self._entrar(self.recep1)

    def _log(self, ato, **dominio):
        return self.env["gz.recepcao.log"].search(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", ato)]
            + [(campo, "=", valor) for campo, valor in dominio.items()])

    # ── busca ───────────────────────────────────────────────────────────
    def test_busca_curta_nao_procura_nem_registra(self):
        html = self._post(AREA + "/buscar", {"q": "Ma"}).text
        self.assertIn("Digite 3 letras ou mais", html)
        self.assertFalse(self._log("buscou"))

    def test_busca_por_cpf_nao_devolve_o_cpf_e_nao_grava_o_texto(self):
        cpf = self.cad.cpf
        html = self._post(AREA + "/buscar", {"q": cpf}).text
        self.assertIn("Abrir pedido", html)
        self.assertIn("Carla ALF Pereira", html)
        # FR6 (dono, 24/10): o resultado traz o CPF inteiro; o registro continua sem o texto buscado
        self.assertIn("%s.%s.%s-%s" % (cpf[:3], cpf[3:6], cpf[6:9], cpf[9:]), html)
        registro = self._log("buscou")
        self.assertEqual(len(registro), 1)
        for campo in ("referencia", "campo", "navegador"):
            self.assertNotIn(cpf, registro[campo] or "")

    def test_busca_nao_mostra_telefone(self):
        titular = self.dados[self.u1.id]["titular"]
        html = self._post(AREA + "/buscar", {"q": titular.name}).text
        self.assertIn(titular.name, html)
        digitos = re.sub(r"\D", "", titular.phone)
        self.assertNotIn(digitos[-8:], re.sub(r"\D", "", html))

    # ── a ficha ─────────────────────────────────────────────────────────
    def test_ficha_mascara_cpf_e_celular(self):
        html = self._get(AREA + "/pedido/%d" % self.cad.id).text
        self.assertIn("Carla ALF Pereira", html)
        # FR6 (dono, 24/10): "o celular e o CPF nunca podem ficar mascarados" na área
        cpf = self.cad.cpf
        self.assertIn("%s.%s.%s-%s" % (cpf[:3], cpf[3:6], cpf[6:9], cpf[9:]), html)
        celular = self.cad.celular
        self.assertIn("(%s) %s-%s" % (celular[:2], celular[2:7], celular[7:]), html)
        # FR2 (auditoria funcional do pr1, R-2): o aviso vem do ESTADO do pedido, não do texto
        # gravado em `alertas` (este pedido não tem nada pendente)
        self.assertNotIn("CPF da dependente já está em outra família", html)
        # R2 (FR2): a conferência grava (o aviso "Somente leitura" do R1 saiu)
        self.assertNotIn("Somente leitura", html)
        self.assertIn("Algo não confere", html)
        self.assertTrue(self._log("abriu_pedido", pedido_id=self.cad.id))

    # ── fotos ───────────────────────────────────────────────────────────
    def test_foto_pela_rota_da_area_registra_quem_e_quando(self):
        resposta = self._get(AREA + "/pedido/%d/foto/foto_conta" % self.cad.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.headers["Content-Type"], "image/jpeg")
        self.assertIn("no-store", resposta.headers["Cache-Control"])
        self.assertEqual(resposta.content[:2], b"\xff\xd8")
        registro = self._log("viu_foto", pedido_id=self.cad.id)
        self.assertEqual(len(registro), 1)
        self.assertEqual(registro.campo, "Conta de luz")
        self.assertEqual(registro.usuario_nome, self.recep1.name)
        self.assertEqual(registro.empresa_id, self.u1)

    def test_foto_nao_sai_pelo_web_content(self):
        anexo = self.env["ir.attachment"].sudo().search([
            ("res_model", "=", "gz.clinica.adesao"), ("res_id", "=", self.cad.id),
            ("res_field", "=", "foto_conta")])
        self.assertTrue(anexo)
        for caminho in ("/web/content/%d" % anexo.id, "/web/image/%d" % anexo.id,
                        "/web/content/gz.clinica.adesao/%d/foto_conta" % self.cad.id,
                        "/web/image/gz.clinica.adesao/%d/foto_conta" % self.cad.id):
            with self.subTest(caminho=caminho):
                resposta = self._get(caminho)
                self.assertNotEqual(resposta.content[:2], b"\xff\xd8", caminho)

    def test_teto_de_fotos_por_hora(self):
        with patch.dict("odoo.addons.gz_portal_recepcao.controllers.area.TETOS", {"viu_foto": 2}):
            for _vez in range(2):
                self.assertEqual(self._get(
                    AREA + "/pedido/%d/foto/foto_conta" % self.cad.id).status_code, 200)
            terceira = self._get(AREA + "/pedido/%d/foto/foto_conta" % self.cad.id)
        self.assertEqual(terceira.status_code, 429)
        self.assertIn("no-store", terceira.headers["Cache-Control"])
        self.assertEqual(len(self._log("viu_foto")), 2)
        self.assertEqual(len(self._log("limite")), 1)

    def test_resolvido_nao_mostra_foto(self):
        resolvido = self.dados[self.u1.id]["resolvido"]
        resolvido.sudo().write({"foto_conta": self.cad.foto_conta})
        self.assertEqual(self._get(AREA + "/pedido/%d" % resolvido.id).status_code, 404)
        self.assertEqual(self._get(
            AREA + "/pedido/%d/foto/foto_conta" % resolvido.id).status_code, 404)
        # mas o histórico dele abre (aba Resolvidos)
        self.assertEqual(self._get(AREA + "/pedido/%d/historico" % resolvido.id).status_code, 200)

    # ── gaveta "Histórico e notas" ──────────────────────────────────────
    def test_gaveta_mostra_os_dados_e_tira_o_link(self):
        interno = self.env.ref("base.user_admin")
        self.cad.with_user(interno).sudo()._message_log(
            body=plaintext2html(NOTA_COM_DADOS), message_type="comment")
        self.cad.sudo().message_post(
            body="<p>Seu link pessoal: https://exemplo.com/adesao/r/1/token-secreto</p>",
            subject="Seu pedido", partner_ids=self.cad.titular_id.ids,
            message_type="comment", subtype_xmlid="mail.mt_comment")
        html = self._get(AREA + "/pedido/%d/historico?fragmento=1" % self.cad.id).text
        self.assertIn("Ligou e disse que traz a conta", html)
        # política única de máscara (27/10/2026): tela da equipe — CPF, telefone e e-mail
        # inteiros; o link (com o token) continua saindo
        for dado in ("529.982.247-25", "99187-6768", "fulana.silva@exemplo.com"):
            with self.subTest(dado=dado):
                self.assertIn(dado, html)
        self.assertNotIn("token-secreto", html)
        self.assertNotIn("•••", html)
        self.assertIn("Mensagem enviada: Seu pedido", html)
        self.assertTrue(self._log("viu_notas", pedido_id=self.cad.id))

    def test_nota_da_recepcionista_conta_como_pessoa(self):
        """FR0 §4: sem a extensão, a nota de quem é portal com o grupo sumiria da gaveta."""
        self.cad.with_user(self.recep1).sudo()._message_log(
            body=plaintext2html("Disse que volta amanhã com o documento."), message_type="comment")
        html = self._get(AREA + "/pedido/%d/historico?fragmento=1" % self.cad.id).text
        self.assertIn("Disse que volta amanhã com o documento.", html)
        self.assertIn("Nota · %s" % self.recep1.name, html)
        pagina = self._get(AREA + "/pedido/%d" % self.cad.id).text
        # V3 (mockup): a contagem é a pílula do botão (`gz-qtd`) e, para o leitor de tela, "(1)"
        self.assertRegex(pagina, r'Histórico e notas <span class="gz-qtd"[^>]*>1</span>'
                                 r'<span class="gz-pular-leitor">\(1\)</span>')

    def test_gaveta_so_traz_do_crm_as_notas_de_pessoa(self):
        """Q16 / UIX-09 (11/11/2026): do lead, só a anotação de pessoa; estágio do CRM e registro
        do sistema ("Um novo lead foi criado…") ficam no Odoo. E a gaveta não fala "chatter"."""
        pedido = self.cad.sudo()
        lead = pedido.lead_id
        if not lead:
            lead = self.env["crm.lead"].sudo().create({"name": "Lead da gaveta"})
            pedido.lead_id = lead
        raiz = self.env.ref("base.partner_root")
        lead._message_log(body=plaintext2html("Um novo lead foi criado e não está atribuído a "
                                              "nenhuma equipe"), author_id=raiz.id)
        lead._message_log(author_id=raiz.id, tracking_value_ids=[(0, 0, {
            "field_id": self.env["ir.model.fields"]._get("crm.lead", "stage_id").id,
            "old_value_char": "Em conferência", "new_value_char": "Contrato assinado"})])
        lead.with_user(self.env.ref("base.user_admin"))._message_log(
            body=plaintext2html("Cliente pediu para ligar depois das 17h."), message_type="comment")
        html = self._get(AREA + "/pedido/%d/historico?fragmento=1" % self.cad.id).text
        self.assertIn("Cliente pediu para ligar depois das 17h.", html, "nota de pessoa no lead: fica")
        self.assertNotIn("Um novo lead foi criado", html)
        self.assertNotIn("Contrato assinado", html)
        self.assertNotIn("chatter", html.lower())

    def test_gaveta_de_outra_unidade_e_404(self):
        alheio = self.dados[self.u2.id]["conferir_cadastro"]
        self.assertEqual(self._get(AREA + "/pedido/%d/historico" % alheio.id).status_code, 404)
        velho = self.dados[self.u1.id]["resolvido_velho"]
        self.assertEqual(self._get(AREA + "/pedido/%d/historico" % velho.id).status_code, 404)

    # ── NOVO desde o último acesso ──────────────────────────────────────
    def test_novo_desde_o_ultimo_acesso(self):
        self.env["gz.recepcao.log"].sudo().create({
            "usuario_id": self.recep1.id, "ato": "unidade", "empresa_id": self.u1.id,
            "data": fields.Datetime.now() - timedelta(hours=2)})
        self.cad.sudo().enviada_em = fields.Datetime.now() - timedelta(minutes=5)
        conf = self.dados[self.u1.id]["conferir"]
        conf.sudo().enviada_em = fields.Datetime.now() - timedelta(hours=5)
        self._entrar(self.recep1)                      # sessão nova: entra de novo na unidade
        # obra 0811 (D-V1): a raiz é o Meu dia; a lista é a da fila
        html = self._get(AREA + "?aba=conferir").text

        def linha(pedido):
            achado = re.search(r'href="%s/pedido/%d">(.*?)</a>' % (AREA, pedido.id), html, re.S)
            self.assertTrue(achado, pedido.name)
            return achado.group(1)

        self.assertIn("gz-novo", linha(self.cad))
        self.assertNotIn("gz-novo", linha(conf))

    def test_dica_por_unidade(self):
        self.assertIn("comece pelos pedidos com prazo vencido", self._get(AREA).text)
        self.u1.gz_rc_dica_conferir = "Confira o documento com calma."
        self.assertIn("Confira o documento com calma.", self._get(AREA).text)
        self.assertNotIn("Confira o documento com calma.",
                         self._get(AREA + "?aba=esperando").text)

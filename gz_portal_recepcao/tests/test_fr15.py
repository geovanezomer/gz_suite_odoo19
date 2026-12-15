# -*- coding: utf-8 -*-
"""FR15 (26/10/2026, dono): as abas pela assinatura, o Editar que entende o que foi feito (troca,
papel, a trava de "trocar a pessoa por aditivo") e o rascunho dos formulários.

* "Esperando o associado" = tudo o que a recepção preencheu e NÃO foi assinado (com "Editar");
  "Para conferir" = tudo o que foi assinado e não aprovado, COM ou SEM fotos ("Falta: …");
* aprovar com foto pedida e não chegada é recusado; a foto que faltava, subida pela recepção,
  recomeça o prazo;
* Editar: nome + nascimento (ou CPF completo + outro) mudando juntos é TROCA, não aditivo; a troca
  é conferida ANTES de gerar termos; com exclusão e a assinatura eletrônica desses termos desligada,
  o envio vai para o PAPEL (vários termos, um anexo por termo).

Vermelho contra `r14`: o assinado sem foto ficava no "Esperando", o contrato da recepção não
assinado não aparecia, o Editar recusava a exclusão com a chave desligada e aceitava trocar a
pessoa por aditivo, e nada disto existia.

Rodar: --test-tags gz_up_fr15
"""
import base64

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, ATO, CSRF, FORM_CONFIRMAR, campos, jpeg, codigo_da_folha
from .comum_r4 import _R4

PARAMETRO_ELETRONICA = "gz_portal_recepcao.saida_eletronica"


@tagged("post_install", "-at_install", "gz_up_fr15", "gz_portal_recepcao")
class TestFr15(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        # o padrão do dono: a assinatura eletrônica dos termos de exclusão nasce DESLIGADA
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO_ELETRONICA, "False")

    def _na_aba(self, pedido, aba, filtro="todos"):
        dominio = self.env["gz.recepcao.consulta"]._gz_dominio_aba(self.unidade, aba, filtro)
        return bool(pedido.sudo().filtered_domain(dominio))

    # ── as abas ────────────────────────────────────────────────────────
    def test_contrato_da_recepcao_nao_assinado_fica_no_esperando_com_editar(self):
        resposta = self._enviar()
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self._pedido()
        self.assertTrue(self._na_aba(pedido, "esperando"), "o enviado e não assinado aparece")
        self.assertFalse(self._na_aba(pedido, "conferir"))
        html = self.url_open(AREA + "?aba=esperando").text
        self.assertIn(pedido.name, html)
        self.assertIn("/recepcao/contratos/pedido/%d/corrigir" % pedido.id, html)
        self.assertIn("Assinar no celular", html)

    def test_assinado_sem_fotos_vai_para_conferir_com_o_que_falta(self):
        resposta = self._enviar(fotos=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self._pedido()
        self._como_pessoa()
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self._como(self.recep)
        self.assertTrue(self._na_aba(pedido, "conferir"))
        self.assertTrue(self._na_aba(pedido, "conferir", "fotos"))
        self.assertFalse(self._na_aba(pedido, "conferir", "prontos"))
        self.assertFalse(self._na_aba(pedido, "esperando"), "assinado não fica no Esperando")
        lista = self.url_open(AREA + "?aba=conferir").text
        self.assertIn("Falta:", lista)
        # 27/10 (dono): o aviso velho "Faltam documentos" saía junto com o "Falta:" — um só
        self.assertNotIn("Faltam documentos", lista)
        # 27/10 (dono): o texto da aba vai dentro da dica, em negrito
        import re
        dica = re.search(r'class="gz-dica".*?</div>', lista, re.S).group(0)
        self.assertRegex(dica, r"<b>Já assinados, do mais urgente")
        self.assertNotIn('class="gz-intro"', lista)
        ficha = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn("Para concluir:", ficha)
        self.assertIn("anexando aqui no cadastro manualmente", ficha)   # 29/10/2026 (dono)
        self.assertNotIn("Faltam documentos", ficha)

    def test_pedido_do_site_nao_assinado_fica_com_o_crm(self):
        resposta = self._enviar()
        pedido = self._pedido()
        # como se a pessoa tivesse começado sozinha pelo site
        pedido.sudo().write({"gz_rc_preenchido": False})
        self.assertFalse(self._na_aba(pedido, "esperando"))

    # ── aprovar e o prazo ──────────────────────────────────────────────
    def test_foto_pedida_e_nao_chegada_barra_a_aprovacao(self):
        pedido = self._cadastro_assinado()
        pedido.sudo().write({"documentos_pendentes": True, "docs_pedidos": "foto_conta"})
        resposta = self._aprovar_na_area(pedido)
        self.assertNotIn("aviso=aprovado", resposta.headers.get("Location", ""))
        self.assertNotEqual(pedido.estado, "concluida")

    def test_foto_que_faltava_subida_pela_recepcao_recomeca_o_prazo(self):
        self._enviar(fotos=False)
        pedido = self._pedido()
        self._como_pessoa()
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self._como(self.recep)
        antigo = pedido.prazo_em
        pedido.sudo().write({"prazo_em": antigo.replace(year=antigo.year - 1), "atrasada": True})
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                 "campo": "foto_conta"}
        arquivo = {"arquivo": ("conta.jpg", base64.b64decode(jpeg((200, 10, 10))), "image/jpeg")}
        with mute_logger(*SILENCIO):
            self.url_open(AREA + "/pedido/%d/substituir" % pedido.id, data=dados, files=arquivo,
                          allow_redirects=False)
        pedido.invalidate_recordset()
        self.assertTrue(pedido.foto_conta)
        self.assertFalse(pedido.atrasada, "o prazo recomeçou")
        self.assertGreater(pedido.prazo_em, antigo.replace(year=antigo.year - 1))

    # ── Editar contrato ────────────────────────────────────────────────
    def test_mudar_nome_e_nascimento_do_dependente_e_troca_nao_aditivo(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        posicao = [d["nome"] for d in form["dependentes"]].index("Lia Pereira Dias")
        _h, revisao, _c = self._editar(vinculo, confirmar=False, ex={posicao: {
            "nome": "Joana Outra Pessoa", "data_nascimento": "2012-01-01"}})
        self.assertIn("parece OUTRA pessoa", revisao.text)
        self.assertNotIn("Confira os dados antes de enviar", revisao.text)

    def test_corrigir_so_o_nome_continua_aditivo(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        posicao = [d["nome"] for d in form["dependentes"]].index("Lia Pereira Dias")
        _h, revisao, _c = self._editar(vinculo, confirmar=False, ex={posicao: {
            "nome": "Lia Pereira Dias Souza"}})
        self.assertIn("Confira os dados antes de enviar", revisao.text, revisao.text[-1500:])
        self.assertIn("Termo aditivo", revisao.text)

    def test_troca_com_as_trocas_esgotadas_entra_a_mais_sem_recusa(self):
        """S1 (sabatina do dono, 06/12; obra ARQ F3): com as trocas esgotadas, a troca NÃO é
        recusada — quem entra conta como inclusão a mais, com a taxa de inclusão (antes, a recusa
        "vaga(s) de substituição" do núcleo)."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        vinculo.plano_id.sudo().with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"trocas_max": 0, "trocas_periodo_meses": 12})
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        posicao = [d["nome"] for d in form["dependentes"]].index("Lia Pereira Dias")
        termos_antes = self.env["gz.contrato"].sudo().search_count([])
        _h, revisao, _c = self._editar(vinculo, confirmar=False, ex={posicao: {
            "sai": "pedido_titular"}}, novos=[{
                "nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02",
                "parentesco": "filho", "cpf": "", "nome_mae": "Rosa Pereira Dias",
                "nome_pai": "Não declarado"}])
        self.assertNotIn("substituição", revisao.text)
        self.assertIn("Confira os dados antes de enviar", revisao.text, revisao.text[-1500:])
        self.assertEqual(self.env["gz.contrato"].sudo().search_count([]), termos_antes)

    def test_exclusao_com_a_chave_desligada_vai_para_o_papel(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        self.assertTrue(form["exclusao_aqui"], "a exclusão voltou ao Editar")
        posicao = [d["vid"] for d in form["dependentes"]].index(lia.id)
        _h, revisao, _c = self._editar(vinculo, ex={posicao: {"sai": "pedido_titular"}},
                                       confirmar=False)
        self.assertIn("papel, aqui na unidade", revisao.text)
        self.assertNotIn("Enviar para o celular do titular", revisao.text)
        # o envio pelo celular (forjado) é recusado; o papel passa
        envio = campos(revisao.text, FORM_CONFIRMAR)
        caminho = AREA + "/editar/%d" % vinculo.id
        with mute_logger(*SILENCIO):
            recusa = self.url_open(caminho, data=dict(envio, etapa="confirmar"),
                                   allow_redirects=False)
        self.assertIn("assinado em papel", recusa.text)
        with mute_logger(*SILENCIO):
            sem_conferir = self.url_open(caminho + "?etapa=confirmar",
                                         data=dict(envio, modo="papel"), allow_redirects=False)
        self.assertIn("o titular precisa estar aqui", sem_conferir.text)
        with mute_logger(*SILENCIO):
            papel = self.url_open(caminho + "?etapa=confirmar",
                                  data=dict(envio, modo="papel", titular_aqui="1"),
                                  allow_redirects=False)
        self.assertEqual(papel.status_code, 303, papel.text[-1500:])
        self.assertIn("imprimir=1", papel.headers["Location"])
        pedido = self._pedido_do_vinculo(vinculo)
        self.assertTrue(pedido.assinatura_papel)
        termo = pedido._gz_termos_a_assinar()
        self.assertTrue(termo)
        self.assertFalse(termo.request_id, "papel: nada no gz_sign, nenhum link")
        self.assertTrue(self._na_aba(pedido, "esperando", "papel"))
        pdf = self.url_open(AREA + "/contrato/%d/termo-papel" % pedido.id)
        self.assertEqual(pdf.headers.get("Content-Type"), "application/pdf")
        # anexa o papel: a exclusão vale
        html = self.url_open(AREA + "/contrato/%d" % pedido.id).text
        with mute_logger(*SILENCIO):
            self.url_open(AREA + "/contrato/%d/anexar-papel" % pedido.id, data={
                "csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                "codigo_folha": codigo_da_folha(pedido)},
                files={"arquivo": ("t.jpg", base64.b64decode(jpeg((9, 9, 9))), "image/jpeg")},
                allow_redirects=False)
        lia.invalidate_recordset()
        self.assertFalse(lia.ativo)

    def test_papel_com_aditivo_e_exclusao_um_anexo_vale_para_os_dois(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        familia = self._familia(vinculo)
        lia = familia.filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        davi = familia - lia
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        vids = [d["vid"] for d in form["dependentes"]]
        _h, revisao, _c = self._editar(vinculo, confirmar=False, ex={
            vids.index(lia.id): {"sai": "pedido_titular"},
            vids.index(davi[:1].id): {"nome_mae": "Rosa Maria Pereira Dias"}})
        self.assertIn("Termo aditivo", revisao.text)
        self.assertIn("Termo de exclusão", revisao.text)
        envio = campos(revisao.text, FORM_CONFIRMAR)
        with mute_logger(*SILENCIO):
            papel = self.url_open(AREA + "/editar/%d?etapa=confirmar" % vinculo.id,
                                  data=dict(envio, modo="papel", titular_aqui="1"),
                                  allow_redirects=False)
        self.assertEqual(papel.status_code, 303, papel.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        termos = pedido._gz_termos_a_assinar()
        self.assertEqual(len(termos), 2)
        html = self.url_open(AREA + "/contrato/%d" % pedido.id).text
        self.assertIn("São 2 termos", html)
        with mute_logger(*SILENCIO):
            self.url_open(AREA + "/contrato/%d/anexar-papel" % pedido.id, data={
                "csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                "codigo_folha": codigo_da_folha(pedido)},
                files={"arquivo": ("t.jpg", base64.b64decode(jpeg((9, 9, 9))), "image/jpeg")},
                allow_redirects=False)
        termos.invalidate_recordset()
        self.assertEqual(set(termos.mapped("estado")), {"assinado"})
        lia.invalidate_recordset()
        self.assertFalse(lia.ativo)
        self.assertEqual(davi[:1].paciente_id.gz_nome_mae, "Rosa Maria Pereira Dias")

    # ── o rascunho ─────────────────────────────────────────────────────
    def test_formularios_guardam_rascunho_na_aba(self):
        html = self.url_open(AREA + "/contrato/novo").text
        self.assertIn('data-gz-rascunho="1"', html)
        self.assertIn('data-gz-rascunho-novo="1"', html)
        js = self.url_open("/gz_portal_recepcao/static/src/js/area.js").text
        self.assertIn("sessionStorage", js)
        # obra 0811 (CD-V2, ODO-7): tema e menu recolhido moram num cookie lido pelo servidor — nenhum
        # JS da área grava no localStorage; o tour do test_v_casca_tours confere no navegador que só
        # o rascunho (gzrc-rascunho:<usuário>:<unidade>:…) fica, no sessionStorage
        for arquivo in ("area.js", "menu.js", "conferencia.js", "contrato_dependentes.js", "correcao.js",
                        "relatorios.js"):
            self.assertNotIn("localStorage.", self.url_open(
                "/gz_portal_recepcao/static/src/js/%s" % arquivo).text, arquivo)


@tagged("post_install", "-at_install", "gz_up_fr15", "gz_portal_recepcao")
class TestFr15PreviaEntrada(_R4, HttpCase):

    def test_previa_conta_quem_sai_no_limite(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        ativos = len(self._familia(vinculo))
        vinculo.plano_id.sudo().with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"dependentes_max": ativos, "trocas_max": 5, "trocas_periodo_meses": 12})
        self.assertTrue(vinculo.gz_previa_entrada(saem=0, entram=1)["erro"], "no teto")
        previa = vinculo.gz_previa_entrada(saem=1, entram=1)
        # onda 3 (T1-A): a prévia ganhou chaves (ficariam, trocas_usadas...); estas não mudam
        self.assertEqual({"erro": previa["erro"], "trocas": previa["trocas"]},
                         {"erro": "", "trocas": 1}, "sai um, entra um: troca, cabe")

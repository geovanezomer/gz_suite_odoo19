# -*- coding: utf-8 -*-
"""FR12 (retorno do dono, 24/10/2026 14:48):

1. o roteiro da tela "Ligar" colado como HTML no editor visual saía com as marcas como TEXTO
   (`&lt;p&gt;👋 &lt;b&gt;Oi…`): o campo das Definições é uma caixa de texto simples que aceita
   HTML, grava limpo, e a migração desescapa UMA vez o valor já salvo (emojis preservados; XSS
   continua barrado na tela);
2. "Número errado" e "Caixa postal" como botões secundários da área (a causa: uma chave `}` que
   faltava em `area.css` desde o rebase da FR8 punha todo o CSS da FR8/FR9/FR11 dentro de um
   `@media (max-width: 640px)` — no computador nada daquilo valia);
3. a lista "Esperando o associado" sem "Capturar no balcão" nas linhas;
4. a ficha (Esperando e Para conferir) com "Upload da conta de luz atualizada", "Upload do
   documento com foto" e "Upload da selfie" abaixo das fotos, o "Capturar no balcão" ali como
   secundário e o alerta; a troca passa pela mesma gravação da captura (unidade, papel, antes da
   aprovação, tipo e tamanho), guarda a anterior no histórico, não muda o estado, não manda nada,
   não mexe no termo, muda a versão vista (a conferência aberta antes não aprova) e fica no
   registro.

(Os botões no navegador, 390 e 1280: `test_fr12_tours.py`.)

Vermelhos contra `entrega-2410b`: não há a migração nem a caixa de texto (o campo é Html), o CSS
tem a chave aberta, os botões discretos são links sublinhados, a lista tem o "Capturar no
balcão", a ficha não tem os "Upload da …" e a rota `/substituir` não existe."""
import base64
import os
import re
from unittest.mock import patch

from odoo.tests import HttpCase, tagged
from odoo.tools import file_open, file_path

from .comum import AREA, jpeg
from .test_fr8 import _FR8
from .test_fr11 import P_ATRASADO, P_RETENCAO, TAG_PERIGOSA, _roteiro

P_DESESCAPADO = "gz_portal_recepcao.roteiros_desescapados"
#: o roteiro como o editor visual gravou o HTML que o dono colou (as marcas viraram texto)
ROTEIRO_DO_DONO = (
    "<p>&lt;p&gt;👋 &lt;b&gt;Oi, {nome}!&lt;/b&gt; Aqui é da recepção da Convsul "
    "&lt;i&gt;{unidade}&lt;/i&gt;.&lt;/p&gt;</p>"
    "<p>&lt;ul&gt;&lt;li&gt;Pedido &lt;b&gt;{pedido}&lt;/b&gt;&lt;/li&gt;&lt;li&gt;Falta só um "
    "passo 😊&lt;/li&gt;&lt;/ul&gt;</p><p>&lt;p&gt;Posso te ajudar agora?&lt;br&gt;&lt;/p&gt;</p>")
ROTEIRO_XSS = (
    "<p>&lt;b&gt;Oi&lt;/b&gt; {nome}&lt;script&gt;alert(1)&lt;/script&gt;"
    "&lt;img src=x onerror=alert(2)&gt;&lt;p onclick=\"alert(3)\"&gt;clique&lt;/p&gt;"
    "&lt;a href=\"javascript:alert(4)\"&gt;link&lt;/a&gt;</p>")
# V6-FICHA Q1 (dono, 10/11): "Enviar …" no lugar de "Upload da …"
UPLOADS = ("Enviar nova conta de luz", "Enviar documento com foto", "Enviar selfie")
ALERTA = ("Caso as imagens não estejam legíveis, você pode solicitar novas imagens. Substituí-las "
          "não reprova e não reenvia para assinatura, apenas atualiza as informações.")


def _jpeg(cor):
    return base64.b64decode(jpeg(cor))


@tagged("post_install", "-at_install", "gz_up_fr12", "gz_portal_recepcao")
class TestFR12Roteiro(_FR8, HttpCase):

    def setUp(self):
        super().setUp()
        self.Param = self.env["ir.config_parameter"].sudo()

    def _tela(self, pedido):
        return self._post(AREA + "/pedido/%d/telefone" % pedido.id, {}, pagina=AREA + "?aba=ligar")

    def _migrar(self, valor, chave=P_ATRASADO):
        self.Param.set_param(chave, valor)
        self.Param.set_param(P_DESESCAPADO, False)
        self.env["res.company"]._gz_rc_roteiros_desescapar()

    def test_o_roteiro_colado_pelo_dono_passa_a_valer(self):
        self._migrar(ROTEIRO_DO_DONO)
        salvo = self.Param.get_param(P_ATRASADO)
        # o HTML colado, como o dono colou (sem a casca do editor visual)
        self.assertTrue(salvo.startswith("<p>👋 <b>Oi, {nome}!</b>"), salvo)
        self.assertNotIn("&lt;", salvo)
        self.assertNotIn("<p><p>", salvo)
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        roteiro = _roteiro(self._tela(docs).text)
        self.assertIn("👋 <b>Oi, Joao!</b>", roteiro)
        self.assertIn("<li>Pedido <b>%s</b></li>" % docs.name, roteiro)
        self.assertIn("😊", roteiro)
        self.assertNotIn("&lt;", roteiro)
        self.assertNotIn("<p></p>", roteiro)
        # UMA vez: a marca fica e a segunda passada não mexe (nem num texto escapado de propósito)
        self.assertTrue(self.Param.get_param(P_DESESCAPADO))
        self.Param.set_param(P_ATRASADO, "<p>&lt;b&gt; é negrito</p>")
        self.env["res.company"]._gz_rc_roteiros_desescapar()
        self.assertEqual(self.Param.get_param(P_ATRASADO), "<p>&lt;b&gt; é negrito</p>")
        # sem marca escapada, o valor não muda
        self._migrar("<p>Só <b>texto</b> &amp; mais</p>", P_RETENCAO)
        self.assertEqual(self.Param.get_param(P_RETENCAO), "<p>Só <b>texto</b> &amp; mais</p>")

    def test_xss_depois_de_desescapar_continua_barrado(self):
        self._migrar(ROTEIRO_XSS)
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        pagina = self._tela(docs).text
        roteiro = _roteiro(pagina)
        self.assertIn("<b>Oi</b>", roteiro)
        self.assertFalse(TAG_PERIGOSA.search(roteiro), roteiro)
        for alerta in ("alert(1)", "alert(2)", "alert(3)", "alert(4)"):
            self.assertNotIn(alerta, pagina)

    def test_definicoes_caixa_de_texto_que_aceita_html(self):
        Definicoes = self.env["res.config.settings"]
        for campo in ("gz_rc_roteiro_atrasado", "gz_rc_roteiro_retencao"):
            self.assertEqual(Definicoes._fields[campo].type, "text", campo)
        visao = Definicoes.get_view(view_type="form")["arch"]
        achado = re.search(r'<field name="gz_rc_roteiro_atrasado"[^>]*>', visao)
        self.assertTrue(achado, "o campo está nas Definições")
        self.assertNotIn('widget="html"', achado.group(0))
        self.assertIn("aceita HTML: &lt;b&gt;, &lt;i&gt;, &lt;br&gt;, &lt;p&gt;, &lt;ul&gt;/&lt;li&gt;",
                      visao)
        # colado na caixa: grava HTML de verdade (com emoji), limpo
        Definicoes.create({
            "gz_rc_roteiro_atrasado": '<p>👋 <b onclick="x()">Oi</b> {nome}</p><script>x()</script>',
        }).execute()
        salvo = self.Param.get_param(P_ATRASADO)
        self.assertEqual(salvo, "<p>👋 <b>Oi</b> {nome}</p>")
        self.assertIn("<b>Oi</b>", str(self.u1._gz_rc_roteiro("atrasado", "Ana", "", "")))


@tagged("post_install", "-at_install", "gz_up_fr12", "gz_portal_recepcao")
class TestFR12Telas(_FR8, HttpCase):

    def test_css_sem_chave_aberta(self):
        # obra 0811 (L2): cada tela tem o seu CSS (o Ligar está no filas.css) — todos os
        # arquivos da área, cada um com as chaves fechadas, e as regras no nível 0 em algum deles
        pasta = file_path("gz_portal_recepcao/static/src/css")
        nivel_da_regra = {}
        for nome in sorted(os.listdir(pasta)):
            if not nome.endswith(".css"):
                continue
            with file_open("gz_portal_recepcao/static/src/css/%s" % nome) as arquivo:
                css = re.sub(r"/\*.*?\*/", "", arquivo.read(), flags=re.S)
            nivel = 0
            for parte in re.finditer(r"[{}]|([^{}]+)(?=\{)", css):
                if parte.group(0) == "{":
                    nivel += 1
                elif parte.group(0) == "}":
                    nivel -= 1
                    self.assertGreaterEqual(nivel, 0, "chave fechada sem abrir em %s" % nome)
                else:
                    for seletor in (".gz-ligar-resultados", ".gz-roteiro", ".gz-btn-discreto",
                                    ".gz-substituir"):
                        if parte.group(1).strip() == seletor:
                            nivel_da_regra[seletor] = min(nivel, nivel_da_regra.get(seletor, nivel))
            self.assertEqual(nivel, 0, "chave aberta no fim do %s" % nome)
        self.assertEqual(nivel_da_regra, dict.fromkeys(
            (".gz-ligar-resultados", ".gz-roteiro", ".gz-btn-discreto", ".gz-substituir"), 0),
            "as regras valem em toda largura (fora de @media)")

    def test_numero_errado_e_caixa_postal_como_botoes(self):
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        html = self._post(AREA + "/pedido/%d/telefone" % docs.id, {},
                          pagina=AREA + "?aba=ligar").text
        bloco = re.search(r'<div class="gz-ligar-discretos">(.*?)</div>', html, re.S)
        self.assertTrue(bloco, "os dois numa linha própria, abaixo dos três de resultado")
        for resultado, rotulo in (("numero_errado", "Número errado"),
                                  ("caixa_postal", "Caixa postal")):
            botao = re.search(r'<button([^>]*)>%s</button>' % rotulo, bloco.group(1))
            self.assertTrue(botao, rotulo)
            self.assertIn('class="gz-btn-discreto"', botao.group(1))
            self.assertIn('data-gz-resultado="%s"' % resultado, botao.group(1))
        self.assertNotIn("gz-link-botao", html)
        # continuam registrando a ligação como antes
        resposta = self._ato_ligacao(docs, {"resultado": "caixa_postal"})
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))

    def test_lista_esperando_sem_capturar_no_balcao(self):
        # FR15 (dono, 26/10): o assinado sem as fotos está no "Para conferir", com o que falta
        html = self.url_open(AREA + "?aba=conferir").text
        docs = self.d1["documentos"]
        linhas = [parte for parte in html.split('class="gz-linha"')[1:] if docs.name in parte]
        self.assertEqual(len(linhas), 1, "o pedido está na lista")
        linha = linhas[0]
        self.assertNotIn("/capturar", linha)
        self.assertIn("Falta:", linha)
        self.assertIn('href="/recepcao/contratos/pedido/%d"' % docs.id, linha)
        self.assertNotIn("Capturar no balcão", html)
        self.assertNotIn(docs.name, self.url_open(AREA + "?aba=esperando").text)

    def _uploads(self, html):
        achado = re.search(r'data-gz-substituir="1">(.*?)</div>\s*</section>', html, re.S)
        return achado.group(1) if achado else ""

    def test_ficha_com_os_uploads_abaixo_das_fotos(self):
        for chave in ("documentos", "conferir_cadastro"):
            pedido = self.d1[chave]
            html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
            fotos = re.search(r'<section class="gz-fotos".*?</section>', html, re.S).group(0)
            bloco = self._uploads(html)
            self.assertTrue(bloco, "%s: os uploads ficam na coluna das fotos" % chave)
            self.assertIn('data-gz-substituir="1"', fotos)
            for rotulo in UPLOADS:
                self.assertIn(rotulo, bloco, chave)
            self.assertEqual(len(re.findall(r'action="/recepcao/contratos/pedido/%d/substituir"'
                                            % pedido.id, bloco)), 3)
            self.assertIn('accept="image/*,application/pdf"', bloco)
            self.assertRegex(bloco, re.compile(r'name="campo" value="foto_selfie"/>\s*<label[^>]*>'
                                               r'.*?accept="image/\*"', re.S),
                             "a selfie não aceita PDF")
            self.assertNotIn('capture="', bloco, "no celular: câmera ou arquivo")
            self.assertIn(ALERTA, bloco)
            self.assertIn("/recepcao/contratos/pedido/%d/capturar" % pedido.id, bloco)
            # o "Capturar no balcão" saiu do bloco de espera (fica Reenviar / Algo não confere…)
            fora = html.replace(bloco, "")
            self.assertNotIn("/capturar", fora, chave)
        # inclusão de dependente (sem fotos do titular): sem os uploads
        html = self.url_open(AREA + "/pedido/%d" % self.d1["conferir"].id).text
        self.assertNotIn("data-gz-substituir", html)


@tagged("post_install", "-at_install", "gz_up_fr12", "gz_portal_recepcao")
class TestFR12Substituir(_FR8, HttpCase):

    def _log(self, ato, pedido):
        return self.env["gz.recepcao.log"].sudo().search(
            [("ato", "=", ato), ("pedido_id", "=", pedido.id)])

    def _subir(self, pedido, campo, bruto, nome="foto.jpg", tipo="image/jpeg", dados=None):
        pagina = AREA + "/pedido/%d" % pedido.id
        csrf, ato, _versao = self._form(pagina)
        valores = dict({"csrf_token": csrf, "ato": ato, "campo": campo}, **(dados or {}))
        return self.url_open(AREA + "/pedido/%d/substituir" % pedido.id, data=valores,
                             files={"arquivo": (nome, bruto, tipo)}, allow_redirects=False)

    def _anteriores(self, pedido):
        return self.env["ir.attachment"].sudo().search([
            ("res_model", "=", pedido._name), ("res_id", "=", pedido.id),
            ("res_field", "=", False), ("description", "=like", "gz_rc_foto_anterior:%")])

    def test_substituir_a_conta_na_conferencia(self):
        pedido = self.d1["conferir_cadastro"].sudo()
        antes = pedido.foto_conta
        estado, termos = pedido.estado, [(t.id, t.estado) for t in pedido._gz_termos_todos()]
        envios = len(pedido.envio_ids)
        pagina = AREA + "/pedido/%d" % pedido.id
        _csrf, _ato, versao_velha = self._form(pagina)
        self.assertTrue(versao_velha)
        resposta = self._subir(pedido, "foto_conta", _jpeg((250, 10, 10)))
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.assertIn("/recepcao/contratos/pedido/%d?aviso=foto_substituida" % pedido.id,
                      resposta.headers["Location"])
        pedido.invalidate_recordset()
        self.assertTrue(pedido.foto_conta)
        self.assertNotEqual(pedido.foto_conta, antes)
        # o pedido não muda de estado, nada vai ao associado, o termo não muda
        self.assertEqual(pedido.estado, estado)
        self.assertEqual(len(pedido.envio_ids), envios)
        self.assertEqual([(t.id, t.estado) for t in pedido._gz_termos_todos()], termos)
        self.assertIn(pedido.id, self._ids("conferir"))
        # a anterior NÃO se perde: anexada a uma nota do histórico, com a recepcionista
        anterior = self._anteriores(pedido)
        self.assertEqual(len(anterior), 1)
        self.assertEqual(anterior.datas, antes)
        self.assertEqual(anterior.description, "gz_rc_foto_anterior:foto_conta")
        nota = pedido.message_ids.filtered(lambda m: anterior in m.attachment_ids)
        self.assertEqual(len(nota), 1)
        self.assertIn("Foto substituída na Gestão de Contratos por %s: Conta de luz"
                      % self.recep1.name, nota.body)
        self.assertEqual(nota.author_id, self.recep1.partner_id)
        # o registro: quem, quando, qual foto
        log = self._log("substituiu_foto", pedido)
        self.assertEqual(len(log), 1)
        self.assertEqual(log.usuario_id, self.recep1)
        self.assertEqual(log.campo, "Conta de luz (substituída)")
        self.assertTrue(log.data)
        # a conferência aberta ANTES não aprova (a versão vista mudou) e o checklist volta sem marca
        recusa = self._ato(AREA + "/pedido/%d/aprovar" % pedido.id,
                           dict(self._checklist_ok(pedido), versao=versao_velha), pagina)
        pedido.invalidate_recordset()
        self.assertNotEqual(pedido.estado, "concluida")
        self.assertIn("O pedido mudou desde que você abriu a conferência", recusa.text)
        ficha = self.url_open(pagina + "?aviso=foto_substituida").text
        self.assertIn("A anterior ficou no histórico", ficha)
        checklist = re.search(r'<ol class="gz-checklist">.*?</ol>', ficha, re.S).group(0)
        self.assertNotIn("checked", checklist)
        # a foto nova abre com o registro de abertura, como as outras
        self.assertEqual(self.url_open(pagina + "/foto/foto_conta").status_code, 200)
        self.assertTrue(self._log("viu_foto", pedido))
        # e aprova normalmente com a versão nova
        self._aprovar(pedido)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "concluida")

    def test_foto_que_faltava_segue_o_fluxo_da_captura_do_balcao(self):
        """Pelo upload (unidade 1) e pela captura do balcão (unidade 2), o pedido do "Esperando"
        sem as fotos fica igual depois que elas chegam."""
        por_upload = self.d1["documentos"].sudo()
        por_captura = self.dados[self.u2.id]["documentos"].sudo()
        self.assertIn(por_upload.id, self._ids("conferir"))   # FR15: assinado sem fotos
        faltam = por_upload._gz_fotos_faltando()
        self.assertTrue(faltam)
        self.assertEqual(faltam, por_captura._gz_fotos_faltando())
        for campo in faltam:
            if campo not in ("foto_conta", "foto_documento", "foto_selfie"):
                continue
            resposta = self._subir(por_upload, campo, _jpeg((20, 20, 220)))
            self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self._entrar(self.recep[self.u2.id])
        pagina = AREA + "/pedido/%d/capturar" % por_captura.id
        for campo in faltam:
            if campo not in ("foto_conta", "foto_documento", "foto_selfie"):
                continue
            csrf, ato, _v = self._form(pagina)
            self.url_open(pagina, data={"csrf_token": csrf, "ato": ato, "campo": campo},
                          files={"arquivo": ("f.jpg", _jpeg((20, 20, 220)), "image/jpeg")},
                          allow_redirects=False)
        (por_upload | por_captura).invalidate_recordset()
        for campo in ("estado", "documentos_pendentes", "docs_pedidos"):
            self.assertEqual(por_upload[campo], por_captura[campo], campo)
        self.assertEqual(por_upload._gz_fotos_faltando(), por_captura._gz_fotos_faltando())
        for aba in ("esperando", "conferir"):
            self.assertEqual(por_upload.id in self._ids(aba),
                             por_captura.id in self._ids(aba, self.u2), aba)
        # foto que não existia: nada a guardar
        self.assertFalse(self._anteriores(por_upload))
        self.assertEqual(self._log("substituiu_foto", por_upload)[:1].campo.split(" (")[-1],
                         "nova)")

    def test_recusas_do_servidor(self):
        pedido = self.d1["conferir_cadastro"].sudo()
        antes = pedido.foto_conta
        # campo fora da lista (o verso e um campo qualquer), PDF na selfie, arquivo que não é foto
        for campo, bruto, nome, tipo in (
                ("foto_documento_verso", _jpeg((1, 2, 3)), "f.jpg", "image/jpeg"),
                ("estado", _jpeg((1, 2, 3)), "f.jpg", "image/jpeg"),
                ("foto_selfie", b"%PDF-1.4\n%%EOF", "f.pdf", "application/pdf"),
                ("foto_conta", b"<html><script>alert(1)</script>", "f.jpg", "image/jpeg")):
            resposta = self._subir(pedido, campo, bruto, nome, tipo)
            self.assertEqual(resposta.status_code, 200, campo)
            self.assertIn("Não deu para fazer isto agora", resposta.text, campo)
        # grande demais: recusado antes de ler tudo
        with patch("odoo.addons.gz_portal_recepcao.controllers.acoes.ARQUIVO_MAXIMO", 500):
            resposta = self._subir(pedido, "foto_conta", _jpeg((9, 9, 9)) + b"0" * 600)
        self.assertIn("grande demais", resposta.text)
        # sem o código de ato (página velha): nada
        resposta = self._subir(pedido, "foto_conta", _jpeg((9, 9, 9)), dados={"ato": ""})
        self.assertIn("Recarregue a página", resposta.text)
        # sem o token CSRF: recusado pelo Odoo
        resposta = self.url_open(AREA + "/pedido/%d/substituir" % pedido.id,
                                 data={"campo": "foto_conta"},
                                 files={"arquivo": ("f.jpg", _jpeg((9, 9, 9)), "image/jpeg")},
                                 allow_redirects=False)
        self.assertIn(resposta.status_code, (400, 403))
        pedido.invalidate_recordset()
        self.assertEqual(pedido.foto_conta, antes)
        self.assertFalse(self._log("substituiu_foto", pedido))
        self.assertFalse(self._anteriores(pedido))

    def test_outra_unidade_inclusao_e_aprovado_nao_trocam(self):
        # IDOR: o pedido de outra unidade com a página (token/ato) da unidade da sessão
        outra = self.dados[self.u2.id]["conferir_cadastro"].sudo()
        antes = outra.foto_conta
        csrf, ato, _v = self._form(AREA + "/pedido/%d" % self.d1["conferir_cadastro"].id)
        resposta = self.url_open(AREA + "/pedido/%d/substituir" % outra.id,
                                 data={"csrf_token": csrf, "ato": ato, "campo": "foto_conta"},
                                 files={"arquivo": ("f.jpg", _jpeg((5, 5, 5)), "image/jpeg")},
                                 allow_redirects=False)
        self.assertNotEqual(resposta.status_code, 303)
        outra.invalidate_recordset()
        self.assertEqual(outra.foto_conta, antes)
        # inclusão de dependente: não tem foto do titular
        inclusao = self.d1["conferir"]
        resposta = self._subir(inclusao, "foto_conta", _jpeg((5, 5, 5)))
        self.assertEqual(resposta.status_code, 404)
        # aprovado: a ficha não abre mais a troca (e a rota recusa)
        pedido = self.d1["conferir_cadastro"].sudo()
        csrf, ato, _v = self._form(AREA + "/pedido/%d" % pedido.id)
        self._aprovar(pedido)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "concluida")
        antes = pedido.foto_conta
        self.url_open(AREA + "/pedido/%d/substituir" % pedido.id,
                      data={"csrf_token": csrf, "ato": ato, "campo": "foto_conta"},
                      files={"arquivo": ("f.jpg", _jpeg((5, 5, 5)), "image/jpeg")},
                      allow_redirects=False)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.foto_conta, antes)
        self.assertFalse(self._log("substituiu_foto", pedido))
        self.assertFalse(self._log("substituiu_foto", outra))

    def test_captura_do_balcao_tambem_guarda_a_anterior_e_a_lgpd_apaga(self):
        pedido = self.d1["conferir_cadastro"].sudo()
        antes = pedido.foto_documento
        pagina = AREA + "/pedido/%d/capturar" % pedido.id
        csrf, ato, _v = self._form(pagina)
        resposta = self.url_open(pagina, data={"csrf_token": csrf, "ato": ato,
                                               "campo": "foto_documento"},
                                 files={"arquivo": ("d.jpg", _jpeg((0, 0, 250)), "image/jpeg")},
                                 allow_redirects=False)
        self.assertIn("aviso=capturado", resposta.headers["Location"])
        anterior = self._anteriores(pedido)
        self.assertEqual(anterior.datas, antes)
        self.assertEqual(anterior.description, "gz_rc_foto_anterior:foto_documento")
        self._subir(pedido, "foto_conta", _jpeg((250, 250, 0)))
        self.assertEqual(len(self._anteriores(pedido)), 2)
        # LGPD: as anteriores saem junto com as fotos do pedido
        pedido._gz_apagar_fotos()
        self.assertFalse(self._anteriores(pedido))
        pedido.invalidate_recordset()
        self.assertFalse(pedido.foto_conta)

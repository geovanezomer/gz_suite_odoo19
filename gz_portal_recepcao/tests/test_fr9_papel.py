# -*- coding: utf-8 -*-
"""FR9 (24/10/2026): a assinatura em papel (offline) no "Novo Contrato de Dependentes".

A pessoa está no balcão sem celular e sem e-mail: a caixa "A pessoa não tem celular e e-mail
disponível no momento" tira a obrigação dos dois e liga "Imprimir PDF para assinatura manual
(offline)" — o contrato é salvo SEM enviar nada e o PDF do termo (com a folha de assinatura e data à
mão) abre para imprimir; o pedido fica em "Esperando o associado" com o selo "Aguardando termo
assinado em papel" e o botão "Anexar termo assinado (foto ou PDF)"; anexado, o termo fica "assinado
em papel" (gz_contratos) e o pedido vai para "Para conferir"; a mesma pessoa aprova. Nada vai para a
aba Ligar. O papel é a prova: na 2ª via, no relatório ("Assinado em papel (anexo)") e no pacote.

Todos falham em `r7int` (a caixa, o botão, as rotas e o caminho interno não existiam)."""
import base64
import html
import io
import re
import secrets
import zipfile
from unittest.mock import patch

from PIL import Image

import odoo
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO, _M2
from odoo.addons.gz_contratos.tests.test_v5_papel_completo import imagens_da, paginas_do
from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import gz_pdf_teste

from .comum import AREA, ATO, CSRF, NAVEGADOR, codigo_da_folha, jpeg, senha, valor
from .test_r1_tours import UTIL
from . import test_r2_contrato_dependentes as r2

NOVO = r2.NOVO
CPF = r2.CPF
CAIXA = "A pessoa não tem celular e e-mail disponível no momento"
BOTAO = "Imprimir PDF para assinatura manual (offline)"
SELO = "Aguardando termo assinado em papel"
ANEXAR = "Anexar termo assinado (foto ou PDF)"
PLANO_B = "O link não chegou ou o celular está sem bateria?"
PLANO_B_FICHA = "Link não chegou? Imprimir para assinar em papel"


def _texto(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


class _Papel(_M2):
    """O Contrato de Dependentes da r2 (o mesmo formulário e os mesmos dados), com o PDF do termo
    de verdade (nos testes o Odoo devolve o HTML do relatório)."""

    _como_recepcionista = r2.TestR2ContratoDependentes._como_recepcionista
    _dados = r2.TestR2ContratoDependentes._dados
    _enviar = r2.TestR2ContratoDependentes._enviar
    _pedido = r2.TestR2ContratoDependentes._pedido

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        self.unidade.write({"gz_rc_ligada": True, "gz_adesao_nome_unidade": "Convsul Teste"})
        self.recep = new_test_user(
            self.env, login="rc_fr9_papel", name="Rosana Papel",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        Relatorio = type(self.env["ir.actions.report"])
        original = Relatorio._render_qweb_pdf

        def pdf_do_termo(rel, report_ref, res_ids=None, data=None):
            if report_ref == "gz_contratos.action_report_contrato":
                termo = rel.env["gz.contrato"].sudo().browse((res_ids or [])[:1])
                return gz_pdf_teste("TERMO %s texto do termo" % termo.name), "pdf"
            return original(rel, report_ref, res_ids=res_ids, data=data)
        trava = patch.object(Relatorio, "_render_qweb_pdf", pdf_do_termo)
        trava.start()
        self.addCleanup(trava.stop)
        self._como_recepcionista()

    def _dados_papel(self, **extra):
        dados = self._dados(celular="", email="", sem_email="", motivo_email="", revisado="",
                            offline="1", modo="papel")
        dados.update(extra)
        return dados

    def _salvar_papel(self, **extra):
        return self._enviar(self._dados_papel(**extra))

    def _anexar(self, pedido, bruto, nome="termo.jpg", tipo="image/jpeg"):
        token = CSRF.search(self.url_open(AREA).text).group(1)
        with mute_logger(*SILENCIO):
            return self.url_open(
                AREA + "/contrato/%d/anexar-papel" % pedido.id,
                data={"csrf_token": token, "ato": secrets.token_urlsafe(18),
                      "codigo_folha": codigo_da_folha(pedido)},
                files={"arquivo": (nome, bruto, tipo)}, allow_redirects=False)

    def _logs(self, ato):
        return self.env["gz.recepcao.log"].search(
            [("usuario_id", "=", self.recep.id), ("ato", "=", ato)])

    def _para_solicitante(self, pedido):
        return pedido.envio_ids.filtered(lambda e: e.destinatario == "solicitante")


@tagged("post_install", "-at_install", "gz_up_fr9", "gz_portal_recepcao")
class TestFR9Papel(_Papel, HttpCase):

    def test_formulario_tem_a_caixa_e_o_botao_desligado(self):
        html = self.url_open(NOVO).text
        self.assertIn(CAIXA, html)
        self.assertIn('name="offline" value="1"', html)
        botao = re.search(r'<button[^>]*data-gz-papel="1"[^>]*>', html).group(0)
        self.assertIn('disabled="disabled"', botao)
        self.assertIn('name="modo" value="papel"', botao)
        self.assertIn(BOTAO, html)
        # abaixo do envio (obra 0811, D-V9: "Enviar pelo WhatsApp e e-mail")
        self.assertLess(html.index("Enviar pelo WhatsApp e e-mail"), html.index(CAIXA))

    def test_sem_a_caixa_marcada_nao_imprime(self):
        resposta = self._enviar(self._dados_papel(offline=""))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn('marque "A pessoa não tem celular e e-mail disponível no momento"',
                      html.unescape(resposta.text))
        self.assertFalse(self._pedido())

    def test_caminho_offline_completo_ate_a_aprovacao(self):
        antes_whats = len(self.enviados)
        resposta = self._salvar_papel()
        self.assertEqual(resposta.status_code, 303, self._erros_da(resposta))
        pedido = self._pedido()
        self.assertIn("/contrato/%d" % pedido.id, resposta.headers["Location"])
        self.assertIn("imprimir=1", resposta.headers["Location"])
        # salvo SEM enviar nada
        self.assertTrue(pedido.assinatura_papel)
        self.assertFalse(pedido.celular)
        self.assertEqual(pedido.estado, "aguardando_assinatura")
        self.assertTrue(pedido._gz_rc_aguarda_papel())
        termo = pedido._gz_termos_a_assinar()
        self.assertEqual(len(termo), 1)
        self.assertEqual(termo.estado, "gerado")
        self.assertTrue(termo.pdf)
        self.assertFalse(termo.request_id, "nenhum pedido no gz_sign: nenhum link, nenhum código")
        self.assertFalse(termo.envio_pendente)
        self._rodar_fila()
        self.assertFalse(self._para_solicitante(pedido), "nada vai para a pessoa")
        self.assertEqual(len(self.enviados), antes_whats)
        self.assertEqual(len(self._logs("contrato_papel")), 1)
        self.assertIn("Termo em papel", pedido.t_sem_email_motivo)
        # a tela: imprimir e anexar
        tela = self.url_open(resposta.headers["Location"]).text
        self.assertIn(SELO, tela)
        self.assertIn(ANEXAR, tela)
        self.assertIn('data-gz-abrir="1"', tela)
        self.assertIn("/contrato/%d/termo-papel" % pedido.id, tela)
        self.assertNotIn("Não chegou? Reenviar", tela)
        # o PDF para imprimir: o termo + a folha da assinatura e da data à mão
        impresso = self.url_open(AREA + "/contrato/%d/termo-papel" % pedido.id)
        self.assertEqual(impresso.status_code, 200)
        self.assertEqual(impresso.headers["Content-Type"], "application/pdf")
        self.assertIn("no-store", impresso.headers["Cache-Control"])
        self.assertTrue(impresso.content.startswith(b"%PDF-"))
        self.assertIn(b"TERMO %s" % termo.name.encode(), impresso.content)
        self.assertIn(b"Assinatura do titular", impresso.content)
        self.assertIn(b"Data: ______ / ______ / __________", impresso.content)
        self.assertEqual(len(self._logs("imprimiu_termo_papel")), 1)
        # "Esperando o associado": o selo e o botão; o filtro "Termo em papel"; fora do Ligar
        lista = self.url_open(AREA + "?aba=esperando").text
        self.assertIn(SELO, lista)
        self.assertIn(ANEXAR, lista)
        self.assertIn('href="/recepcao/contratos/contrato/%d"' % pedido.id, lista)
        self.assertIn(pedido.name, self.url_open(AREA + "?aba=esperando&filtro=papel").text)
        self.assertNotIn(pedido.name, self.url_open(AREA + "?aba=esperando&filtro=celular").text)
        pedido.sudo().aviso_falhou = True       # nem com o alerta de mensagem que falhou
        self.assertNotIn(pedido.name, self.url_open(AREA + "?aba=ligar").text)
        # anexar o termo assinado → "Para conferir"
        resposta = self._anexar(pedido, base64.b64decode(jpeg((240, 240, 230), (320, 400))))
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        self.assertIn("aviso=papel_anexado", resposta.headers["Location"])
        pedido.invalidate_recordset()
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(termo.assinatura_meio, "papel")
        self.assertEqual(termo.papel_por_id, self.recep)
        self.assertTrue(termo.papel_em and termo.data_assinatura)
        self.assertEqual(termo.papel_mimetype, "image/jpeg")
        self.assertEqual(pedido.estado, "pendente")
        self.assertFalse(pedido._gz_rc_aguarda_papel())
        self.assertEqual(len(self._logs("anexou_termo_papel")), 1)
        self.assertIn(pedido.name, self.url_open(AREA + "?aba=conferir").text)
        self._rodar_fila()
        self.assertFalse(self._para_solicitante(pedido), "nem o \"em aprovação\" vai para a pessoa")
        acompanhar = self.url_open(AREA + "/contrato/%d" % pedido.id).text
        self.assertIn("O termo assinado em papel está anexado ao pedido.", acompanhar)
        self.assertNotIn("A cópia do termo foi para o WhatsApp dela.", acompanhar)
        # a conferência mostra o termo em papel
        ficha = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn("Assinado em papel", ficha)
        # a mesma pessoa aprova (A9: a marca "preenchido e aprovado pela mesma pessoa")
        dados = {"csrf_token": CSRF.search(ficha).group(1), "ato": ATO.search(ficha).group(1),
                 "versao": valor(ficha, "versao"),
                 "uc4": "6789"}
        dados.update({"c%d" % n: "sim" for n in (1, 2, 3, 5, 6)})
        with mute_logger(*SILENCIO):
            aprovado = self.url_open(AREA + "/pedido/%d/aprovar" % pedido.id, data=dados,
                                     allow_redirects=False)
        self.assertIn("aviso=aprovado", aprovado.headers.get("Location", ""), aprovado.text[-800:])
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(pedido.gz_rc_mesma_pessoa)
        # o aceite do vínculo: "presencial", com o papel como documento
        vinculo = pedido.titular_vinculo_id.sudo()
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(vinculo.aceite_metodo, "presencial")
        self.assertEqual(vinculo.aceite_documento, termo.papel_documento)
        self.assertIn("impresso e assinado à mão", vinculo.aceite_evidencia)
        self._rodar_fila()
        self.assertFalse(self._para_solicitante(pedido), "nem o \"aprovado\" (sem canal)")
        # a 2ª via (V5-PDF): o termo COMPLETO e, no lugar da folha de assinatura, a foto do papel
        # (a última página) — como o eletrônico, sem o selo eletrônico
        foto = Image.open(io.BytesIO(base64.b64decode(termo.papel_documento))).size
        segunda = self.url_open(AREA + "/pedido/%d/contrato" % pedido.id)
        self.assertEqual(segunda.status_code, 200)
        self.assertEqual(segunda.headers["Content-Type"], "application/pdf")
        paginas = paginas_do(base64.b64encode(segunda.content))
        self.assertEqual(len(paginas), 2, "a página do termo + a do papel")
        self.assertIn("TERMO %s" % termo.name, paginas[0].extract_text())
        self.assertEqual(imagens_da(paginas[-1]), [foto])
        # o relatório: "Assinado em papel (anexo)", sem QR; o pacote leva o papel
        relatorio = self.url_open(AREA + "/relatorio?periodo=7").text
        self.assertIn("Assinado em papel (anexo)", relatorio)
        self.assertIn(termo.name, relatorio)
        html = self.url_open(AREA + "/relatorio").text
        pacote = self.url_open(AREA + "/relatorio/pacote", data={
            "csrf_token": CSRF.search(html).group(1), "periodo": "7"}, allow_redirects=False)
        self.assertEqual(pacote.status_code, 200, pacote.text[-800:])
        arquivo = zipfile.ZipFile(io.BytesIO(pacote.content))
        papel = [n for n in arquivo.namelist() if n.endswith("_papel.pdf")]
        self.assertEqual(len(papel), 1, arquivo.namelist())
        self.assertTrue(papel[0].startswith(termo.name.replace("/", "-")))
        # V5-PDF: o mesmo PDF da 2ª via — nº de páginas = as do termo + o papel; a última, a foto
        self.assertEqual(arquivo.read(papel[0]), segunda.content)
        self.assertNotIn("LEIA-ME.txt", arquivo.namelist())
        self.assertIn("1 contrato(s)", self._logs("exportou_pacote").campo)

    def test_pdf_tambem_vale_e_arquivo_estranho_nao(self):
        self.assertEqual(self._salvar_papel().status_code, 303)
        pedido = self._pedido()
        # texto que finge ser foto: recusado, nada muda
        recusa = self._anexar(pedido, b"isto nao e uma foto", "termo.jpg")
        self.assertEqual(recusa.status_code, 200)
        self.assertIn("o termo assinado", _texto(recusa.text))
        self.assertTrue(pedido._gz_rc_aguarda_papel())
        # vazio
        self.assertIn("O arquivo não chegou", _texto(self._anexar(pedido, b"", "").text))
        # PDF: aceito
        pdf = gz_pdf_teste("termo assinado escaneado")
        ok = self._anexar(pedido, pdf, "escaneado.pdf", "application/pdf")
        self.assertEqual(ok.status_code, 303, ok.text[-600:])
        termo = pedido._gz_termos().sorted("id")[-1:]
        self.assertEqual(termo.papel_mimetype, "application/pdf")
        self.assertEqual(base64.b64decode(termo.papel_documento), pdf)
        # já assinado: um segundo anexo não é aceito (nem a impressão)
        segundo = self._anexar(pedido, pdf, "outro.pdf", "application/pdf")
        self.assertIn("não está esperando o termo assinado em papel", _texto(segundo.text))
        self.assertEqual(base64.b64decode(termo.papel_documento), pdf)
        self.assertEqual(self.url_open(AREA + "/contrato/%d/termo-papel" % pedido.id).status_code,
                         404)

    def test_pedido_eletronico_imprime_e_anexa_papel_plano_b(self):
        """13/11 (dono): "o link não chegou / o celular ficou sem bateria" — o pedido que foi pelo
        celular também pode ser impresso e assinado em papel para seguir (o Plano B). Antes da
        decisão este caso era recusado (o teste antigo, `test_pedido_eletronico_nao_anexa_papel`)."""
        resposta = self._enviar()        # o caminho de sempre: o link vai ao celular
        self.assertEqual(resposta.status_code, 303)
        pedido = self._pedido()
        self.assertFalse(pedido.assinatura_papel)
        termo = pedido._gz_termos_a_assinar()
        self.assertEqual(termo.estado, "em_assinatura")
        link = termo.request_id
        self.assertTrue(link)
        # a tela de acompanhamento: o reenviar continua e aparece o Plano B
        tela = _texto(self.url_open(AREA + "/contrato/%d" % pedido.id).text)
        self.assertIn("Não chegou? Reenviar", tela)
        self.assertIn(PLANO_B, tela)
        self.assertIn(ANEXAR, tela)
        self.assertNotIn(SELO, tela, "o selo do papel é só do pedido que nasceu em papel")
        # a ficha do Esperando também leva ao Plano B
        self.assertIn(PLANO_B_FICHA, _texto(self.url_open(AREA + "/pedido/%d" % pedido.id).text))
        # imprime: o termo + a folha da assinatura à mão
        impresso = self.url_open(AREA + "/contrato/%d/termo-papel" % pedido.id)
        self.assertEqual(impresso.status_code, 200)
        self.assertTrue(impresso.content.startswith(b"%PDF-"))
        self.assertIn(b"Assinatura do titular", impresso.content)
        # anexa: o termo fica assinado em papel, o link deixa de valer, o pedido vai a conferir
        ok = self._anexar(pedido, base64.b64decode(jpeg((240, 240, 230), (320, 400))))
        self.assertEqual(ok.status_code, 303, ok.text[-800:])
        pedido.invalidate_recordset()
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(termo.assinatura_meio, "papel")
        self.assertEqual(link.sudo().state, "cancelado", "o link do celular deixa de valer")
        self.assertFalse(termo.envio_pendente)
        self.assertEqual(pedido.estado, "pendente")
        self.assertFalse(pedido.assinatura_papel, "a pessoa tem celular: as mensagens seguem")
        acompanhar = self.url_open(AREA + "/contrato/%d" % pedido.id).text
        self.assertIn("O termo assinado em papel está anexado ao pedido.", acompanhar)
        # já assinado: não imprime nem anexa de novo
        self.assertEqual(self.url_open(AREA + "/contrato/%d/termo-papel" % pedido.id).status_code,
                         404)

    def test_plano_b_assinado_pelo_celular_antes_nao_anexa_papel(self):
        """Imprimiu o Plano B, mas a pessoa assinou pelo celular antes: o papel não é aceito."""
        self.assertEqual(self._enviar().status_code, 303)
        pedido = self._pedido()
        self.assertEqual(self.url_open(AREA + "/contrato/%d/termo-papel" % pedido.id).status_code,
                         200)
        termo = pedido._gz_termos_a_assinar()
        termo.sudo().write({"estado": "assinado", "data_assinatura": termo.create_date})
        recusa = self._anexar(pedido, base64.b64decode(jpeg()))
        self.assertIn("não está esperando o termo assinado em papel", _texto(recusa.text))
        self.assertEqual(termo.assinatura_meio, "eletronica")

    def test_outra_unidade_e_quem_nao_e_da_area_nao_anexam(self):
        self.assertEqual(self._salvar_papel().status_code, 303)
        pedido = self._pedido()
        outra = self.env["res.company"].create({"name": "Outra unidade FR9", "gz_rc_ligada": True})
        estranha = new_test_user(
            self.env, login="rc_fr9_outra", name="Olga Outra",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=outra.id, company_ids=[(6, 0, outra.ids)])
        self.opener.cookies.clear()
        self.authenticate(estranha.login, senha(estranha))
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.assertEqual(self.url_open(AREA + "/contrato/%d" % pedido.id).status_code, 404)
        self.assertEqual(self.url_open(AREA + "/contrato/%d/termo-papel" % pedido.id).status_code,
                         404)
        token = CSRF.search(self.url_open(AREA).text).group(1)
        resposta = self.url_open(AREA + "/contrato/%d/anexar-papel" % pedido.id,
                                 data={"csrf_token": token, "ato": "x" * 20},
                                 files={"arquivo": ("t.jpg", base64.b64decode(jpeg()), "image/jpeg")},
                                 allow_redirects=False)
        self.assertIn(resposta.status_code, (303, 404))
        self.assertTrue(pedido._gz_rc_aguarda_papel(), "o termo continua esperando")

    def test_campo_do_servidor_e_caminho_interno(self):
        self.assertEqual(self._salvar_papel().status_code, 303)
        pedido = self._pedido()
        termo = pedido._gz_termos_a_assinar()
        equipe = new_test_user(self.env, login="rc_fr9_equipe", groups="base.group_user",
                               company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        from odoo.exceptions import AccessError, UserError
        with self.assertRaises(UserError):
            termo.with_user(equipe).write({"assinatura_meio": "papel"})
        with self.assertRaises(AccessError):
            pedido.with_user(equipe).write({"assinatura_papel": False})
        self.assertTrue(getattr(type(termo)._gz_assinar_em_papel, "_api_private", False))

    def _erros_da(self, resposta):
        return resposta.text[-1500:] if resposta.status_code != 303 else ""


# ── no navegador: o formulário a 390 (toque) e a 1280 ───────────────────────
FORMULARIO = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const caixa = document.getElementById("gz-sem-canal");
        const botao = document.querySelector("[data-gz-papel]");
        const celular = document.getElementById("gz-cel");
        const email = document.getElementById("gz-email");
        const revisar = document.querySelector("[data-gz-revisar]");
        if (!caixa || !botao) { falhas.push("sem a caixa ou o botão"); fim(); return; }
        if (!botao.disabled) { falhas.push("o botão começa ligado"); }
        if (!celular.required || !email.required) { falhas.push("celular e e-mail deviam começar obrigatórios"); }
        if (revisar.compareDocumentPosition(caixa) & Node.DOCUMENT_POSITION_PRECEDING) {
            falhas.push("a caixa não está abaixo do Enviar pelo WhatsApp e e-mail");
        }
        if (!caixa.closest("label").textContent.includes("A pessoa não tem celular e e-mail disponível no momento")) {
            falhas.push("o texto da caixa");
        }
        // obra 0811 (D-V9): a caixa e o botão moram no passo 3 (Assinatura); com JS só o passo
        // atual aparece — aqui o passo 3 é mostrado direto (os passos têm o tour próprio, test_v_contratos_tours)
        document.querySelectorAll("[data-gz-passo]").forEach((p) => { p.hidden = p.id !== "gz-passo-3"; });
        caixa.click();
        if (botao.disabled) { falhas.push("marcada, o botão não ligou"); }
        if (celular.required || email.required) { falhas.push("marcada, celular/e-mail continuam obrigatórios"); }
        const r = botao.getBoundingClientRect();
        if (r.right > document.documentElement.clientWidth + 1 || r.width < 40) { falhas.push("o botão sai da tela: " + r.right); }
        if (!botao.textContent.includes("Imprimir PDF para assinatura manual (offline)")) { falhas.push("o texto do botão"); }
        caixa.click();
        if (!botao.disabled || !celular.required) { falhas.push("desmarcada, não voltou"); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

ACOMPANHAR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const texto = document.body.textContent.replace(/\s+/g, " ");
        for (const esperado of ["Aguardando termo assinado em papel", "Imprimir PDF do termo",
                                "Anexar termo assinado (foto ou PDF)"]) {
            if (!texto.includes(esperado)) { falhas.push("sem: " + esperado); }
        }
        for (const el of document.querySelectorAll(".gz-acompanhar .gz-btn")) {
            if (el.getBoundingClientRect().right > document.documentElement.clientWidth + 1) {
                falhas.push("botão sai da tela: " + el.textContent.trim());
            }
        }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasFR9(_Papel):

    def _rodar(self):
        self.browser_js(NOVO, FORMULARIO, login=self.recep.login, timeout=120)
        self.assertEqual(self._salvar_papel().status_code, 303)
        pedido = self._pedido()
        self.browser_js(AREA + "/contrato/%d" % pedido.id, ACOMPANHAR, login=self.recep.login,
                        timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr9", "gz_portal_recepcao")
class TestFR9TelasCelular(_TelasFR9, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_fr9_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_fr9", "gz_portal_recepcao")
class TestFR9TelasComputador(_TelasFR9, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_fr9_no_computador(self):
        self._rodar()

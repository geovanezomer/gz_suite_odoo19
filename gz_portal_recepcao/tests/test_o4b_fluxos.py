# -*- coding: utf-8 -*-
"""Onda 4 do ciclo do contrato, frente O4B (25/11/2026): as portas a partir da PESSOA no balcão e
a prova do papel com código.

* **Cancelar o contrato** a partir da ficha (`/familia/<titular>/cancelar`): a tela da saída já no
  cancelamento do titular, com a família e "O que vai acontecer" (S2), o botão com o NOME — sem
  menu, cartão e CPF;
* **C6/SEG-1** — a folha de assinatura traz o CÓDIGO (e o QR); ao anexar o papel, a recepção digita
  o código e o servidor confere: errado ou ausente = recusa, nada muda; certo = a saída na hora
  (sem espera para o associado); a conferência semanal vai ao gestor;
* **Voltar a ser associado** (`/voltar` pelo CPF e `/familia/<titular>/voltar`): o cadastro
  ARQUIVADO é achado, o formulário vem preenchido, a multa antiga só informa (D5 revista), os
  dependentes antigos vêm para marcar, e a aprovação conclui como readesão (linha nova) sem
  duplicar o cadastro.

Vermelhos contra o `o2_integra` (ec8474a): todos — as rotas, os campos do código e o achado do
cadastro arquivado não existem lá. Rodar: --test-tags gz_o4b
"""
import base64
import io
import re
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf

from .comum import AREA, ATO, CSRF, arvore, jpeg
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import UC_ATUAL, _R4

SAIDA = AREA + "/saida"
FAMILIA = AREA + "/familia"
VOLTAR = AREA + "/voltar"
#: literais (o teste carrega também contra o código antigo, para o vermelho)
PARAMETRO_DESDE = "gz_portal_recepcao.papel_codigo_desde"


def _texto_pdf(conteudo):
    from odoo.tools.pdf import PdfFileReader
    leitor = PdfFileReader(io.BytesIO(conteudo))
    return " ".join(pagina.extract_text() or "" for pagina in leitor.pages)


def _form_inteiro(html, form_id):
    """O que o navegador mandaria do formulário `form_id` SEM ninguém digitar: os campos de texto
    com o valor que já vêm, os ocultos, as caixas MARCADAS e os selects (a opção marcada)."""
    form = arvore(html).xpath('//form[@id="%s"]' % form_id)
    assert form, "a página não trouxe o formulário %s" % form_id
    lido = {}
    for campo in form[0].iter("input", "select"):
        nome = campo.get("name")
        if not nome or campo.get("disabled") is not None:
            continue
        if campo.tag == "select":
            marcadas = [o.get("value") for o in campo.iter("option")
                        if o.get("selected") is not None]
            valores = marcadas[-1:] or [next(iter(campo.iter("option"))).get("value")]
        else:
            tipo = (campo.get("type") or "text").lower()
            if tipo in ("checkbox", "radio"):
                if campo.get("checked") is None:
                    continue
                valores = [campo.get("value", "on")]
            elif tipo == "file":
                continue
            else:
                valores = [campo.get("value", "")]
        lido.setdefault(nome, []).extend(valores)
    return {nome: (lista if len(lista) > 1 else lista[0]) for nome, lista in lido.items()}


class _O4b(_R4):

    def setUp(self):
        super().setUp()
        # o padrão do dono: os termos de saída em papel (sem a assinatura eletrônica)
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal_recepcao.saida_eletronica", "False")

    def _cancelar_pela_ficha(self, vinculo, motivo="custo", **extra):
        """A ficha → "Cancelar o contrato" → "Cancelar o contrato de … e gerar o PDF". Devolve
        (a página da saída, a resposta do salvar)."""
        pagina = self.url_open(FAMILIA + "/%d/cancelar" % vinculo.id)
        self.assertEqual(pagina.status_code, 200, pagina.text[-800:])
        dados = {"csrf_token": CSRF.search(pagina.text).group(1),
                 "ato": ATO.search(pagina.text).group(1), "etapa": "salvar",
                 "tipo": "cancelamento", "cpf": CPF_DIGITOS, "motivo": motivo}
        dados.update(extra)
        with mute_logger(*SILENCIO):
            return pagina, self.url_open(SAIDA, data=dados, allow_redirects=False)

    def _termo(self, resposta):
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        return self.env["gz.contrato"].sudo().browse(numero)

    def _anexar(self, termo, codigo_folha=None):
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1)}
        if codigo_folha is not None:
            dados["codigo_folha"] = codigo_folha
        arquivo = {"arquivo": ("termo.jpg", base64.b64decode(jpeg((20, 90, 20))), "image/jpeg")}
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA + "/%d/anexar" % termo.id, data=dados, files=arquivo,
                                     allow_redirects=False)
        termo.invalidate_recordset()
        return resposta

    def _folha(self, termo):
        """A folha de assinatura como sai na impressão (o PDF do termo, nos testes, não é PDF)."""
        return self.env["gz.recepcao.saida"].sudo()._gz_folha(self.unidade, termo)


# ── Cancelar o contrato a partir da pessoa ─────────────────────────────
@tagged("post_install", "-at_install", "gz_o4b", "gz_portal_recepcao")
class TestO4bCancelarDaPessoa(_O4b, HttpCase):

    def test_da_ficha_abre_a_saida_com_a_familia_e_o_que_vai_acontecer(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        nomes = sorted(self._familia(vinculo).paciente_id.mapped("name"))
        self.assertEqual(len(nomes), 2)
        ficha = self.url_open(FAMILIA + "/%d" % vinculo.id).text
        self.assertIn('href="%s/%d/cancelar"' % (FAMILIA, vinculo.id), ficha)
        self.assertNotIn("%s/%d/voltar" % (FAMILIA, vinculo.id), ficha,
                         "titular ativo: o cartão Voltar some")
        pagina, resposta = self._cancelar_pela_ficha(vinculo)
        texto = pagina.text
        self.assertIn("O que vai acontecer", texto)
        for nome in nomes:
            self.assertIn(nome, texto)
        self.assertIn("Saem junto e perdem o desconto", texto)
        self.assertIn("Sem multa: dentro dos 7 dias", texto)
        titular = vinculo.paciente_id.name
        self.assertIn("Cancelar o contrato de %s e de mais 2 pessoa(s)" % titular, texto)
        self.assertNotIn("gz-tom-perigo", texto, "vermelho só na recusa (UX-7)")
        self.assertNotIn('name="cpf" class="gz-campo"', texto, "sem redigitar o CPF")
        termo = self._termo(resposta)
        self.assertEqual(termo.gz_rc_saida, "cancelamento")
        self.assertEqual(termo.vinculo_id, vinculo)
        self.assertTrue(vinculo.ativo, "nada cancela antes do papel")

    def test_titular_encerrado_ou_dependente_nao_abre(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        dependente = self._familia(vinculo)[:1]
        self.assertEqual(self.url_open(FAMILIA + "/%d/cancelar" % dependente.id).status_code, 404)
        vinculo.gz_cancelar_contrato("Encerrado (o4b)", isentar_multa=True)
        self.assertEqual(self.url_open(FAMILIA + "/%d/cancelar" % vinculo.id).status_code, 404)


# ── C6: o código da folha ──────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_o4b", "gz_portal_recepcao")
class TestO4bCodigoDaFolha(_O4b, HttpCase):

    def test_folha_traz_o_codigo_e_o_qr(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _pagina, resposta = self._cancelar_pela_ficha(vinculo)
        termo = self._termo(resposta)
        self.assertFalse(termo.gz_rc_papel_codigo, "o código nasce na impressão")
        texto = _texto_pdf(self._folha(termo))
        codigo = termo.gz_rc_papel_codigo
        self.assertRegex(codigo, r"^[A-HJ-NP-Z2-9]{8}$")
        self.assertIn("%s-%s" % (codigo[:4], codigo[4:]), texto)
        self.assertIn("ASSINATURA DO TERMO", texto, "a folha de sempre continua por baixo")
        self.assertEqual(self._folha(termo) and termo.gz_rc_papel_codigo, codigo,
                         "imprimir de novo não troca o código")
        pagina_termo = self.url_open(SAIDA + "/%d" % termo.id).text
        self.assertIn('name="codigo_folha"', pagina_termo)
        self.assertNotIn(codigo, pagina_termo, "a tela nunca mostra o código: ele vem do papel")

    def test_codigo_ausente_ou_errado_recusa_e_nada_muda(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _pagina, resposta = self._cancelar_pela_ficha(vinculo)
        termo = self._termo(resposta)
        self._folha(termo)
        for digitado, frase in (("", "Digite o código da folha"),
                                ("AAAA-AAAA", "O código digitado não é o da folha")):
            recusa = self._anexar(termo, digitado)
            self.assertEqual(recusa.status_code, 200)
            self.assertIn(frase, recusa.text)
            self.assertNotEqual(termo.estado, "assinado")
            vinculo.invalidate_recordset()
            self.assertTrue(vinculo.ativo, "código errado não cancela nada")
        erros = self.env["gz.recepcao.log"].sudo().search(
            [("usuario_id", "=", self.recep.id), ("ato", "=", "papel_codigo_errado")])
        self.assertEqual(len(erros), 1, "a tentativa errada fica no registro")

    def test_termo_nunca_impresso_pede_a_impressao(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _pagina, resposta = self._cancelar_pela_ficha(vinculo)
        termo = self._termo(resposta)
        recusa = self._anexar(termo, "K7QM-3XP9")
        self.assertIn("ainda não foi impresso pelo sistema", recusa.text)
        self.assertTrue(vinculo.ativo)

    def test_codigo_certo_conclui_na_hora_e_entra_na_conferencia_semanal(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        familia = self._familia(vinculo)
        _pagina, resposta = self._cancelar_pela_ficha(vinculo)
        termo = self._termo(resposta)
        self._folha(termo)
        codigo = termo.gz_rc_papel_codigo
        digitado = " %s %s " % (codigo[:4].lower(), codigo[4:].lower())
        feito = self._anexar(termo, digitado)
        self.assertEqual(feito.status_code, 303, feito.text[-800:])
        self.assertIn("saida_concluida", feito.headers.get("Location", ""))
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(termo.gz_rc_papel_codigo_estado, "conferido")
        vinculo.invalidate_recordset()
        familia.invalidate_recordset()
        self.assertFalse(vinculo.ativo, "a cascata roda na hora: o código não cria espera")
        self.assertFalse(familia.filtered("ativo"))
        # a conferência semanal do gestor: uma tarefa por unidade, sem repetir na semana
        Contrato = self.env["gz.contrato"].sudo()
        tarefas = lambda: self.env["mail.activity"].sudo().search([  # noqa: E731
            ("res_model", "=", "res.partner"), ("res_id", "=", self.unidade.partner_id.id),
            ("summary", "like", "Conferir os papéis anexados")])
        self.assertTrue(Contrato._cron_gz_rc_papeis_semana())
        self.assertEqual(len(tarefas()), 1)
        self.assertEqual(tarefas().user_id, self.gestor)
        self.assertIn(termo.name, str(tarefas().note))
        self.assertFalse(Contrato._cron_gz_rc_papeis_semana(), "não repete na mesma semana")
        self.assertEqual(len(tarefas()), 1)
        # o gestor marca "Conferi o papel"; a recepção (e o portal) não
        with self.assertRaises(AccessError):
            termo.with_user(self.recep).action_gz_rc_papel_conferido()
        self.gestor.sudo().write({"group_ids": [(4, self.env.ref(
            "gz_contratos.group_gz_contrato_user").id)]})
        termo.with_user(self.gestor).action_gz_rc_papel_conferido()
        self.assertEqual(termo.gz_rc_papel_conferido_por_id, self.gestor)

    def test_folha_impressa_antes_da_versao_e_aceita_sem_codigo(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _pagina, resposta = self._cancelar_pela_ficha(vinculo)
        termo = self._termo(resposta)
        # a migração grava a hora da atualização: o termo criado antes dela não tem código
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO_DESDE, fields.Datetime.to_string(
            fields.Datetime.now() + timedelta(hours=1)))
        feito = self._anexar(termo, "")
        self.assertEqual(feito.status_code, 303, feito.text[-800:])
        self.assertEqual(termo.gz_rc_papel_codigo_estado, "sem_codigo")
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)

    def test_campos_do_codigo_so_pelo_servidor(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _pagina, resposta = self._cancelar_pela_ficha(vinculo)
        termo = self._termo(resposta)
        admin = self.env.ref("base.user_admin")
        with self.assertRaisesRegex(UserError, "só pelo sistema"):
            termo.with_user(admin).write({"gz_rc_papel_codigo": "AAAAAAAA"})
        with self.assertRaisesRegex(UserError, "só pelo sistema"):
            termo.with_user(admin).write({"gz_rc_papel_codigo_estado": "conferido"})


# ── Voltar a ser associado ─────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_o4b", "gz_portal_recepcao")
class TestO4bVoltar(_O4b, HttpCase):

    def _encerrado(self):
        pedido = self._contrato_aprovado()
        vinculo = pedido.titular_vinculo_id
        familia = self._familia(vinculo)
        vinculo.gz_cancelar_contrato("Mudou de cidade (o4b)", isentar_multa=True)
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)
        self.assertFalse(vinculo.paciente_id.active, "premissa: quem sai é arquivado")
        return vinculo, familia

    def _cadastros_do_cpf(self, cpf):
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        return Partner.search([("is_paciente", "=", True)]).filtered(
            lambda p: re.sub(r"\D", "", p.vat or "") == cpf)

    def test_voltar_pela_ficha_preenchido_conclui_como_readesao_sem_duplicar(self):
        vinculo, familia = self._encerrado()
        pessoa = vinculo.paciente_id
        davi = familia.filtered(lambda v: v.paciente_id.vat).paciente_id
        self.assertTrue(davi)
        ficha = self.url_open(FAMILIA + "/%d" % vinculo.id).text
        self.assertIn('href="%s/%d/voltar"' % (FAMILIA, vinculo.id), ficha)
        self.assertNotIn("%s/%d/cancelar" % (FAMILIA, vinculo.id), ficha)
        pagina = self.url_open(FAMILIA + "/%d/voltar" % vinculo.id)
        self.assertEqual(pagina.status_code, 200, pagina.text[-800:])
        html = pagina.text
        self.assertIn("Voltar a ser associado", html)
        self.assertIn(pessoa.name, html)
        self.assertIn("contrato NOVO", html)
        self.assertNotIn("carência", html.lower())
        self.assertNotIn('class="gz-erro"', html)
        dados = _form_inteiro(html, "gz-voltar")
        self.assertEqual(dados.get("uc"), UC_ATUAL, "a UC do último contrato vem preenchida")
        self.assertEqual(sorted(dados.get("volta") or []), sorted(str(v.id) for v in familia),
                         "os dependentes do contrato anterior vêm marcados")
        dados["revisado"] = "1"
        # as fotos tiradas no balcão (a conta de luz nova e o documento), como no Contrato novo
        fotos = {"foto_conta": ("conta.jpg", base64.b64decode(jpeg((200, 200, 200))), "image/jpeg"),
                 "foto_documento": ("doc.jpg", base64.b64decode(jpeg((10, 200, 10))), "image/jpeg")}
        with mute_logger(*SILENCIO):
            envio = self.url_open(FAMILIA + "/%d/voltar" % vinculo.id, data=dados, files=fotos,
                                  allow_redirects=False)
        self.assertEqual(envio.status_code, 303, envio.text[-1500:])
        self.assertIn("/contrato/", envio.headers["Location"])
        pedido = self._pedido()
        self.assertEqual(pedido.tipo, "cadastro")
        self.assertEqual(pedido.cadastro_existente_id, pessoa, "o pedido é do cadastro que existe")
        self.assertEqual(len(pedido.dependente_ids), 2)
        # a pessoa assina no celular dela e a recepção aprova: a linha NOVA, "Readesão"
        self._como_pessoa()
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self._como(self.recep)
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""), (
            resposta.status_code, [" ".join(e.text_content().split()) for e in arvore(resposta.text).xpath('//*[contains(@class,"gz-erro")]')], pedido.estado, pedido.alertas
            if "alertas" in pedido._fields else "", pedido.dependente_ids.mapped("motivo")))
        novo = pedido.titular_vinculo_id
        self.assertNotEqual(novo, vinculo, "a volta é LINHA NOVA")
        self.assertTrue(novo.ativo)
        self.assertFalse(vinculo.ativo, "a linha antiga não é religada (D6)")
        self.assertEqual(novo.paciente_id, pessoa)
        self.assertEqual(novo.evento_ids.filtered(lambda e: e.tipo == "adesao").mapped("motivo"),
                         ["Readesão"])
        self.assertEqual(len(self._cadastros_do_cpf(CPF_DIGITOS)), 1, "nada duplicado")
        self.assertTrue(pessoa.active, "desarquivado ao voltar")
        self.assertIn(davi, self._familia(novo).paciente_id, "Davi voltou junto, o mesmo cadastro")

    def test_voltar_pelo_cpf_acha_o_arquivado(self):
        vinculo, _familia = self._encerrado()
        html = self.url_open(VOLTAR).text
        with mute_logger(*SILENCIO):
            achou = self.url_open(VOLTAR, data={"csrf_token": CSRF.search(html).group(1),
                                                "cpf": CPF_DIGITOS})
        self.assertEqual(achou.status_code, 200)
        self.assertIn('id="gz-voltar"', achou.text)
        self.assertIn('action="%s/%d/voltar"' % (FAMILIA, vinculo.id), achou.text)
        with mute_logger(*SILENCIO):
            nada = self.url_open(VOLTAR, data={"csrf_token": CSRF.search(html).group(1),
                                               "cpf": _cpf("731846219")})
        self.assertIn("Não achamos cadastro com este CPF", nada.text)
        self.assertNotIn('id="gz-voltar"', nada.text)

    def test_quem_esta_ativo_nao_volta(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self.assertEqual(self.url_open(FAMILIA + "/%d/voltar" % vinculo.id).status_code, 404)
        html = self.url_open(VOLTAR).text
        with mute_logger(*SILENCIO):
            ativo = self.url_open(VOLTAR, data={"csrf_token": CSRF.search(html).group(1),
                                                "cpf": CPF_DIGITOS})
        self.assertIn("já é titular com contrato ativo", ativo.text)

    def test_multa_antiga_so_informa_e_a_volta_segue(self):
        vinculo, _familia = self._encerrado()
        termo = self.env["gz.contrato"].sudo().with_context(tracking_disable=True).create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_cancelamento").id,
            "company_id": self.unidade.id, "vinculo_id": vinculo.id})
        self.env.cr.execute(
            "UPDATE gz_contrato SET gz_rc_saida = 'cancelamento', gz_rc_saida_multa = 150, "
            "gz_rc_saida_multa_estado = 'a_conferir' WHERE id = %s", (termo.id,))
        termo.invalidate_recordset()
        html = self.url_open(FAMILIA + "/%d/voltar" % vinculo.id).text
        self.assertIn("Multa do contrato anterior em aberto (só para informar)", html)
        self.assertIn("R$ 150,00", html)
        self.assertNotIn('class="gz-erro"', html, "a multa não é recusa (D5 revista)")
        dados = dict(_form_inteiro(html, "gz-voltar"), revisado="1")
        with mute_logger(*SILENCIO):
            envio = self.url_open(FAMILIA + "/%d/voltar" % vinculo.id, data=dados,
                                  allow_redirects=False)
        self.assertEqual(envio.status_code, 303, envio.text[-1500:])

    def test_contrato_novo_de_sempre_tambem_usa_o_cadastro_arquivado(self):
        """A causa (gz_clinica_adesao, `_gz_pedido_novo`): pela recepção, o CPF do ex-associado
        ARQUIVADO é o mesmo cadastro — antes nascia como pessoa nova e a aprovação esbarrava no CPF
        único de paciente."""
        vinculo, _familia = self._encerrado()
        resposta = self._enviar(self._dados(dep_nome=[], dep_data_nascimento=[],
                                            dep_parentesco=[], dep_cpf=[], dep_nome_mae=[],
                                            dep_nome_pai=[]))
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        pedido = self._pedido()
        self.assertEqual(pedido.cadastro_existente_id, vinculo.paciente_id)
        self.assertEqual(pedido.titular_id, vinculo.paciente_id,
                         "provado pelo celular do cadastro: o pedido usa o cadastro")

# -*- coding: utf-8 -*-
"""Obra 0811 — lote R-FAM, a parte da área: a FICHA DA FAMÍLIA e o que mora nela.

* O2 / CD-V5: `GET /recepcao/contratos/familia/<vínculo do TITULAR>`; o id do dependente, forjado,
  enorme, com dígito Unicode ou de outra unidade dá o MESMO 404 neutro;
* D3/D4: o contato inteiro (com "Atualizar contato"), as pessoas, "Completar CPF", "Fez 18 sem CPF"
  (e o "Lembrete" no "O que fazer agora");
* item 15 (BUG-05): "Contratos desta família" — Baixar (só termo desta família), "Enviar ao
  associado" (o momento `segunda_via` do N2b) e "Não pediu esta cópia" (a fila descartada e a cópia
  revogada);
* item 16a (BUG-06): "Registrar para o gestor" — protocolo, C7 com o celular ATUAL ("registrada
  para envio"), o falecimento com a certidão (em base64 ao núcleo), a separação que só oferece os
  dependentes, o apelido `isencao_multa`, o código de ato contra o duplo clique;
* Q5: "Completar CPF" pelo núcleo, com a foto do documento em base64;
* O9: a chave `erro_codigo` do CPF de dependente na saída (a tela testa a chave, não o texto); na
  obra 0512 (Q49) ela aponta a saída assinada pelo próprio dependente adulto;
* os slots (PLANO §5.3) e o `?de=` do Contrato novo (BUG-11, pela herança do controlador).
"""
import base64
import re
import secrets
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, arvore, jpeg, valor
from .comum_r3 import DAVI_CPF
from .comum_r4 import _R4

#: um CPF válido que nenhum cadastro do banco-modelo usa
LIA_CPF = _cpf("418273650")


def _erros(html):
    return re.findall(r'class="gz-erro"[^>]*>([^<]*)<', html)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao", "rfam_area")
class Test0811Familia(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        self.pedido = self._contrato_aprovado()
        self.vinculo = self.pedido.titular_vinculo_id
        self.titular = self.vinculo.paciente_id
        familia = self._familia(self.vinculo)
        self.lia = familia.filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        self.davi = familia.filtered(lambda v: v.paciente_id.name == "Davi Pereira Dias")
        self.assertTrue(self.lia and self.davi)
        self.ficha_url = AREA + "/familia/%d" % self.vinculo.id

    # ── utilidades ──────────────────────────────────────────────────────
    def _postar(self, caminho, dados=None, pagina=None, arquivos=None, ato=None):
        html = arvore(self.url_open(pagina or self.ficha_url).text)
        dados = dict(dados or {}, csrf_token=valor(html, "csrf_token"),
                     ato=ato or secrets.token_urlsafe(24))
        with mute_logger(*SILENCIO):
            return self.url_open(caminho, data=dados, files=arquivos, allow_redirects=False)

    def _log(self, ato):
        return self.env["gz.recepcao.log"].sudo().search([("ato", "=", ato)])

    def _foto(self):
        return ("doc.jpg", base64.b64decode(jpeg((20, 20, 220))), "image/jpeg")

    # ── a ficha (O2; CD-V5) ─────────────────────────────────────────────
    def test_ficha_abre_pelo_vinculo_do_titular_com_contato_e_pessoas(self):
        antes = len(self._log("abriu_pedido"))
        resposta = self.url_open(self.ficha_url)
        self.assertEqual(resposta.status_code, 200)
        html = resposta.text
        self.assertIn("gz-tela-familia", html)
        self.assertIn("(48) 99123-4567", html, "D3: o celular inteiro")
        self.assertIn("Família (3 pessoas)", html)
        self.assertIn("Contratos desta família", html)
        # obra 2811 (F3.5, PRD-5): o cartão "Com o gestor" (C8), escondido por CSS, saiu da ficha
        self.assertNotIn("gz-familia-gestor", html)
        self.assertNotIn('id="gz-fam-gestor"', html)
        self.assertIn("/editar/%d/contato" % self.vinculo.id, html,
                      "D3: o \"Atualizar contato\" do R-SEG")
        # Lia (sem CPF) tem o "Completar CPF"; Davi (com CPF) não
        self.assertIn("/familia/%d/cpf/%d" % (self.vinculo.id, self.lia.id), html)
        self.assertNotIn("/familia/%d/cpf/%d" % (self.vinculo.id, self.davi.id), html)
        # sem ato novo no registro: a abertura conta como "abriu_pedido", com o CPF inteiro
        self.assertEqual(len(self._log("abriu_pedido")), antes + 1)
        self.assertEqual(self._log("abriu_pedido")[:1].campo, "CPF e celular completos")
        self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
        self.assertNotIn("style=", html.split('id="gz-conteudo"', 1)[-1])

    def test_ficha_id_forjado_dependente_ou_de_outra_unidade_da_404_neutro(self):
        neutro = self.url_open(AREA + "/familia/999999999")
        self.assertEqual(neutro.status_code, 404)
        for ref in (str(self.lia.id), "1234567890123", "١٢", "abc"):
            resposta = self.url_open(AREA + "/familia/%s" % ref)
            self.assertEqual(resposta.status_code, 404, ref)
            self.assertEqual(resposta.text, neutro.text, ref)
        outra = self.env["res.company"].create({"name": "Outra unidade (R-FAM)"})
        self.vinculo.convenio_id.sudo().convenio_company_id = outra
        resposta = self.url_open(self.ficha_url)
        self.assertEqual(resposta.status_code, 404)
        self.assertEqual(resposta.text, neutro.text)

    def test_destaque_do_dependente_e_fez_18_sem_cpf_com_lembrete(self):
        lia = self.lia.paciente_id
        hoje = self.unidade._gz_hoje()
        lia.sudo().data_nascimento = hoje.replace(year=hoje.year - 18) - timedelta(days=3)
        html = self.url_open(self.ficha_url + "?pessoa=%d" % self.lia.id).text
        self.assertIn("Fez 18 sem CPF", html)
        self.assertIn("gz-familia-destaque", html)
        itens = self.env["gz.recepcao.consulta"]._gz_o_que_fazer(self.unidade)
        self.assertTrue([i for i in itens if i["selo"] == "Lembrete"
                         and "Lia Pereira Dias" in i["titulo"]], itens)

    # ── Completar CPF (Q5) ─────────────────────────────────────────────
    def test_completar_cpf_pelo_nucleo_com_a_foto_em_base64(self):
        caminho = AREA + "/familia/%d/cpf/%d" % (self.vinculo.id, self.lia.id)
        pagina = self.url_open(caminho)
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("não gera termo novo", pagina.text)
        # sem a foto: recusa, nada muda
        resposta = self._postar(caminho, {"cpf": LIA_CPF, "conferiu": "1"}, pagina=caminho)
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(_erros(resposta.text))
        self.assertFalse(self.lia.paciente_id.vat)
        # com a foto e o "conferi": o núcleo grava o CPF e o anexo (a foto chegou em base64)
        resposta = self._postar(caminho, {"cpf": LIA_CPF, "conferiu": "1"}, pagina=caminho,
                                arquivos={"foto": self._foto()})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        self.assertIn("feito=cpf", resposta.headers["Location"])
        lia = self.lia.paciente_id
        lia.invalidate_recordset()
        self.assertEqual(re.sub(r"\D", "", lia.vat or ""), re.sub(r"\D", "", LIA_CPF))
        anexo = self.env["ir.attachment"].sudo().search(
            [("res_model", "=", "res.partner"), ("res_id", "=", lia.id)], order="id desc",
            limit=1)
        self.assertTrue(anexo)
        self.assertTrue(anexo.raw.startswith(b"\xff\xd8"), "a foto chegou inteira (base64 → bytes)")
        self.assertIn("CPF completado", self.url_open(resposta.headers["Location"]).text)

    def test_completar_cpf_de_quem_nao_e_da_familia_da_404(self):
        outro = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("id", "not in", self._familia(self.vinculo).ids + self.vinculo.ids)], limit=1)
        resposta = self.url_open(AREA + "/familia/%d/cpf/%d" % (self.vinculo.id, outro.id))
        self.assertEqual(resposta.status_code, 404)

    # ── Registrar para o gestor (item 16a) ─────────────────────────────
    def test_gestor_registra_com_protocolo_e_celular_atual(self):
        janela = self.ficha_url + "/gestor"
        self.assertIn("Sobre o quê?", self.url_open(janela).text)
        ato = secrets.token_urlsafe(24)
        resposta = self._postar(janela, {"motivo": "cobranca", "pessoa": str(self.titular.id),
                                         "frase": "Veio em dobro na conta de outubro."},
                                pagina=janela, ato=ato)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        registro = self.env["gz.clinica.registro.gestor"].sudo().search(
            [("vinculo_id", "=", self.vinculo.id)])
        self.assertEqual(len(registro), 1)
        self.assertEqual(registro.motivo, "cobranca")
        self.assertTrue(resposta.headers["Location"].endswith("/gestor/%d" % registro.id))
        feito = self.url_open(resposta.headers["Location"]).text
        self.assertIn(registro.name, feito)
        self.assertIn("Mensagem registrada para envio ao WhatsApp de", feito, "C7")
        self.assertIn("(48) 99123-4567", feito, "C7: o celular ATUAL do cadastro")
        # o duplo clique (o mesmo código) não registra de novo
        resposta = self._postar(janela, {"motivo": "cobranca", "pessoa": str(self.titular.id),
                                         "frase": "Veio em dobro."}, pagina=janela, ato=ato)
        self.assertIn("aviso=repetido", resposta.headers.get("Location", ""))
        self.assertEqual(self.env["gz.clinica.registro.gestor"].sudo().search_count(
            [("vinculo_id", "=", self.vinculo.id)]), 1)
        # obra 2811 (F3.5): o protocolo fica no "Registrado para o gestor" (acima) e no Odoo; a ficha
        # não desenha mais o cartão escondido "Com o gestor"
        self.assertNotIn(registro.name, self.url_open(self.ficha_url).text)
        # o resultado de outro registro (id forjado) é neutro
        self.assertEqual(self.url_open(self.ficha_url + "/gestor/999999").status_code, 404)

    def test_unidade_sem_gestor_registra_e_vai_ao_administrador(self):
        """V4 (conselho V3, PRD-1, lado da área): a unidade sem responsável não desliga mais o
        "Registrar para o gestor" (o registro vai ao administrador, `gz_clinica_adesao`) e o Meu
        dia não tem mais o aviso diário "unidade sem gestor". Antes: a janela escondia o
        formulário e o Meu dia trazia "Esta unidade não tem gestor cadastrado".
        Obra 2811 (F2.2): quem recebe é a regra única — os responsáveis, depois os gestores da
        unidade, por último o administrador. Sem responsável mas com gestor, vai ao gestor (sem o
        aviso); sem responsável e sem gestor ativo, ao administrador."""
        self.unidade.sudo().gz_adesao_responsavel_ids = [(5, 0, 0)]
        janela = self.ficha_url + "/gestor"
        self.assertIn(self.gestor, self.unidade.sudo()._gz_adesao_responsaveis())
        self.assertNotIn("o registro vai ao administrador", self.url_open(janela).text)
        self.gestor.sudo().active = False
        html = self.url_open(janela).text
        self.assertIn("Sobre o quê?", html, "o formulário aparece")
        self.assertIn("o registro vai ao administrador", html)
        resposta = self._postar(janela, {"motivo": "cobranca", "pessoa": str(self.titular.id),
                                         "frase": "Veio em dobro na conta de outubro."},
                                pagina=janela)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        self.assertEqual(self.env["gz.clinica.registro.gestor"].sudo().search_count(
            [("vinculo_id", "=", self.vinculo.id)]), 1)
        dia = self.url_open(AREA).text
        self.assertNotIn("não tem gestor cadastrado", dia)
        itens = self.env["gz.recepcao.consulta"]._gz_o_que_fazer(self.unidade)
        self.assertFalse([i for i in itens if i.get("selo") == "Sem gestor"])

    def test_gestor_separacao_so_oferece_os_dependentes(self):
        html = self.url_open(self.ficha_url + "/gestor?motivo=separacao&pessoa=%d"
                             % self.davi.paciente_id.id).text
        opcoes = re.findall(r'<option value="(\d+)"', html)
        self.assertEqual(sorted(int(o) for o in opcoes),
                         sorted((self.lia | self.davi).paciente_id.ids))
        self.assertRegex(html, r'value="separacao"\s+checked')
        # isencao_multa (o nome que a saída usa) marca "Isenção de multa"
        html = self.url_open(self.ficha_url + "/gestor?motivo=isencao_multa").text
        self.assertRegex(html, r'value="multa"\s+checked')
        resposta = self._postar(self.ficha_url + "/gestor",
                                {"motivo": "separacao", "pessoa": str(self.davi.paciente_id.id),
                                 "frase": "Quer sair sem o pai."})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        feito = self.url_open(resposta.headers["Location"]).text
        self.assertIn("Nenhuma mensagem foi enviada (separação)", feito)

    def test_gestor_falecimento_com_certidao_em_base64(self):
        ontem = (self.unidade._gz_hoje() - timedelta(days=1)).isoformat()
        resposta = self._postar(self.ficha_url + "/gestor",
                                {"motivo": "falecimento", "pessoa": str(self.davi.paciente_id.id),
                                 "data": ontem}, arquivos={"certidao": self._foto()})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        davi = self.davi.paciente_id
        davi.invalidate_recordset()
        self.assertTrue(davi.gz_falecimento_informado)
        self.assertTrue(davi.gz_msg_suspensa_em)
        feito = self.url_open(resposta.headers["Location"]).text
        self.assertIn("Para dizer à família", feito)
        self.assertIn("Nenhuma mensagem foi enviada (falecimento)", feito)
        self.assertIn("Falecimento informado", self.url_open(self.ficha_url).text)

    def test_gestor_pelo_pedido(self):
        janela = AREA + "/pedido/%d/gestor" % self.pedido.id
        self.assertEqual(self.url_open(janela + "?motivo=conta_luz").status_code, 200)
        resposta = self._postar(janela, {"motivo": "conta_luz",
                                         "pessoa": str(self.titular.id),
                                         "frase": "A conta está no nome da esposa."},
                                pagina=janela)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        self.assertIn("/pedido/%d/gestor/" % self.pedido.id, resposta.headers["Location"])
        self.assertEqual(self.url_open(resposta.headers["Location"]).status_code, 200)

    # ── Contratos desta família (item 15) ──────────────────────────────
    def _termo(self):
        termos = self.vinculo.sudo()._gz_termos_da_familia().filtered(
            lambda t: t.estado == "assinado")
        self.assertTrue(termos)
        return termos[0]

    def test_baixar_so_termo_desta_familia(self):
        termo = self._termo()
        antes = len(self._log("baixou_contrato"))
        resposta = self.url_open(self.ficha_url + "/termo/%d" % termo.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("attachment", resposta.headers.get("Content-Disposition", ""))
        self.assertEqual(len(self._log("baixou_contrato")), antes + 1)
        outro = self.env["gz.contrato"].sudo().search(
            [("id", "not in", self.vinculo.sudo()._gz_termos_da_familia().ids)], limit=1)
        for ref in (str(outro.id) if outro else "999999", "999999999"):
            self.assertEqual(self.url_open(self.ficha_url + "/termo/%s" % ref).status_code, 404)

    def test_enviar_ao_associado_e_nao_pediu_esta_copia(self):
        termo = self._termo()
        html = self.url_open(self.ficha_url).text
        self.assertIn("/termo/%d/enviar" % termo.id, html, _erros(html))
        resposta = self._postar(self.ficha_url + "/termo/%d/enviar" % termo.id)
        self.assertEqual(resposta.status_code, 303, resposta.text[-600:])
        self.assertIn("feito=copia", resposta.headers["Location"])
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        envios = Envio.search([("momento", "=", "segunda_via"),
                               ("chave", "=like", "segunda_via:%d:%%" % termo.id)])
        self.assertEqual(len(envios), 1)
        self.assertTrue(envios.chave.startswith("segunda_via:%d:1" % termo.id), envios.chave)
        html = self.url_open(self.ficha_url).text
        self.assertIn("/termo/%d/nao_pediu" % termo.id, html)
        resposta = self._postar(self.ficha_url + "/termo/%d/nao_pediu" % termo.id)
        self.assertEqual(resposta.status_code, 303, resposta.text[-600:])
        self.assertIn("feito=nao_pediu", resposta.headers["Location"])
        envios.invalidate_recordset()
        self.assertNotIn(envios.estado, ("pendente", "limitado"))
        vivas = self.env["gz.clinica.adesao.copia"].sudo().search(
            [("contrato_id", "=", termo.id), ("revogada_em", "=", False),
             ("expira_em", ">", fields.Datetime.now())])
        self.assertFalse(vivas)
        self.assertNotIn("/termo/%d/nao_pediu" % termo.id, self.url_open(self.ficha_url).text)

    def test_enviar_termo_forjado_da_404(self):
        resposta = self._postar(self.ficha_url + "/termo/999999/enviar")
        self.assertEqual(resposta.status_code, 404)

    # ── O9/Q49: a chave do CPF de dependente na saída ──────────────────
    def test_saida_cpf_de_dependente_traz_a_chave(self):
        """Obra 0512 (Q49): o CPF do dependente adulto aponta a saída assinada por ELE ("Sair do
        convênio (assinado por ele)"), não mais o registro do gestor como separação (O9)."""
        achado = self.env["gz.recepcao.saida"].sudo()._gz_buscar(
            self.unidade, "exclusao", DAVI_CPF)
        self.assertEqual(achado.get("erro_codigo"), "so_o_titular", achado)
        self.assertEqual(achado["sair_url"], "/recepcao/contratos/familia/%d/sair_proprio/%d"
                         % (self.vinculo.id, self.davi.id))
        self.assertEqual(achado["familia_url"], "/recepcao/contratos/familia/%d" % self.vinculo.id)
        self.assertNotIn("gestor_url", achado)
        self.assertNotIn("gestor", achado["erro"])
        self.assertIn("Sair do convênio (assinado por ele)", achado["erro"])

    # ── os slots (PLANO §5.3) ──────────────────────────────────────────
    def _render(self, slot, **valores):
        return str(self.env["ir.qweb"]._render("gz_portal_recepcao.%s" % slot, valores))

    def test_slots(self):
        html = self._render("slot_gestor_link", motivo="outro",
                            contato={"vinculo_id": self.vinculo.id})
        self.assertIn("/familia/%d/gestor?motivo=outro" % self.vinculo.id, html)
        html = self._render("slot_gestor_link", motivo="separacao",
                            gestor_url="/recepcao/contratos/familia/1/gestor?motivo=separacao")
        self.assertIn("familia/1/gestor?motivo=separacao", html)
        html = self._render("slot_gestor_link", motivo="conta_luz", ficha={"id": self.pedido.id})
        self.assertIn("/pedido/%d/gestor?motivo=conta_luz" % self.pedido.id, html)
        self.assertNotIn("<a", self._render("slot_gestor_link", motivo="outro"))
        html = self._render("slot_dependente_acoes", vinculo_id=self.vinculo.id,
                            d={"vid": self.lia.id, "cpf": ""})
        self.assertIn("/familia/%d/cpf/%d" % (self.vinculo.id, self.lia.id), html)
        self.assertNotIn("<a", self._render("slot_dependente_acoes", vinculo_id=self.vinculo.id,
                                            d={"vid": self.davi.id, "cpf": DAVI_CPF}))
        html = self._render("slot_saida_concluida", t={"contrato_novo": [
            {"nome": "Davi", "url": AREA + "/contrato/novo?de=1&p=2"}]})
        self.assertIn("Abrir um Contrato novo para Davi", html)
        self.assertIn("/pedido/%d/gestor" % self.pedido.id,
                      self._render("slot_ficha_gestor", ficha={"id": self.pedido.id}))
        extra = self.env["gz.recepcao.consulta"]._gz_ficha_extra(self.pedido)
        html = self._render("slot_ficha_familia", extra=extra, csrf="x",
                            novo_ato=lambda: "y")
        self.assertIn("Contratos desta família", html)
        self.assertIn(self.ficha_url, html)

    # ── BUG-11: o Contrato novo preenchido por `?de=` (herança) ────────
    def test_contrato_novo_preenchido_por_de(self):
        Saida = type(self.env["gz.recepcao.saida"])
        dados = {"nome": "Davi Pereira Dias", "cpf": "915.851.260-xx", "nascimento": "1999-03-02"}
        with patch.object(Saida, "_gz_contrato_novo_de", lambda s, u, t, v=None: dict(dados)):
            html = self.url_open(AREA + "/contrato/novo?de=12&p=34").text
        self.assertIn('value="Davi Pereira Dias"', html)
        self.assertIn('value="1999-03-02"', html)
        # sem `de`, o formulário de sempre (vazio)
        self.assertNotIn('value="Davi Pereira Dias"', self.url_open(AREA + "/contrato/novo").text)

    # ── junção com L2/L4 ───────────────────────────────────────────────
    def test_busca_do_topo_leva_a_ficha_da_familia(self):
        # Q9 (obra 2811): o CPF de UMA família só vai direto à ficha (o dependente com a linha dele
        # em destaque); por nome, a lista com o "Editar contrato" (OP, 25/11)
        resposta = self._postar(AREA + "/buscar", {"q": DAVI_CPF}, pagina=AREA)
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(resposta.headers["Location"].endswith(
            "/familia/%d?pessoa=%d" % (self.vinculo.id, self.davi.id)),
            "o dependente abre a família do titular com a linha dele em destaque")
        html = self._postar(AREA + "/buscar", {"q": "Davi Pereira"}, pagina=AREA).text
        self.assertIn("/familia/%d?pessoa=%d" % (self.vinculo.id, self.davi.id), html)
        self.assertIn("Editar contrato", html)
        self.assertNotIn("Ver a família", html)

    def test_saida_com_cpf_de_dependente_oferece_a_saida_assinada_por_ele(self):
        """Obra 0512 (Q49): era "oferece o gestor da família" (O9, separação)."""
        resposta = self._postar(AREA + "/saida", {"etapa": "buscar", "tipo": "exclusao",
                                                  "cpf": DAVI_CPF}, pagina=AREA + "/saida")
        self.assertIn("Este CPF é de um dependente", resposta.text)
        self.assertIn("/familia/%d/sair_proprio/%d" % (self.vinculo.id, self.davi.id),
                      resposta.text)
        self.assertNotIn("motivo=separacao", resposta.text)

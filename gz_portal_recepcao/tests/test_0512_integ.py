# -*- coding: utf-8 -*-
"""Obra 0512 (família e contrato), frente INTEGRAÇÃO + BALCÃO parte 2 (gz_portal_recepcao).

* Q49/Q49a — "Sair do convênio (assinado por ele)": na linha do dependente ADULTO, a prévia e o
  termo de exclusão que o PRÓPRIO dependente assina no papel (contratante = ele); anexado o papel, a
  saída é a do núcleo (`gz_sair_pelo_proprio`): sem gestor, sem UC dele, sem multa, sem gastar
  vaga, o titular avisado. O CPF do dependente na busca da saída aponta essa ação (não mais o
  registro do gestor como "separacao", O9). Vermelho no 0811z10/main: a ação, a rota, o campo
  `gz_rc_pelo_proprio` e a `sair_url` não existiam (a busca devolvia `gestor_url` de separação).
* Q47 — a regra de adulto do núcleo no balcão: a recusa aparece como texto na tela, e no óbito sem
  dependente adulto o cartão e o aviso apontam "Cancelar por falecimento (sem multa)". Vermelho no
  main: o cartão dizia "outro da família assume" mesmo só com crianças.
* Q50 — a janela "Registrar para o gestor" mostra o prazo de CADA motivo (1 dia útil na "Saída por
  engano"). Vermelho no main: uma data só, sempre de 2 dias úteis.

Rodar: --test-tags gz_0512_integ
"""
import io
import re
import secrets

from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.tests import fabrica
from odoo.addons.gz_clinica_adesao.models.registro_gestor import data_escrita
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from ..models.ator import Ator
from .comum import AREA, arvore, codigo_da_folha, valor
from .comum_r3 import DAVI_CPF
from .test_o4a_porta import _Porta, _erros, _texto


def _texto_pdf(conteudo):
    from odoo.tools.pdf import PdfFileReader
    leitor = PdfFileReader(io.BytesIO(conteudo))
    return " ".join(" ".join((pagina.extract_text() or "").split()) for pagina in leitor.pages)


class _Integ(_Porta):

    def _janela(self, vinculo):
        return AREA + "/familia/%d/sair_proprio/%d" % (self.vinculo.id, vinculo.id)

    def _postar(self, caminho, dados):
        html = self._abrir(caminho)
        dados = dict(dados, csrf_token=valor(html, "csrf_token"),
                     ato=valor(html, "ato") or secrets.token_urlsafe(24),
                     # E5: a versão da prévia do motor que a tela mostrou
                     **({"versao": valor(html, "versao")} if valor(html, "versao") else {}))
        with mute_logger(*SILENCIO):
            return self.url_open(caminho, data=dados, allow_redirects=False)

    def _anexar(self, termo):
        pagina = self._abrir(AREA + "/saida/%d" % termo.id)
        dados = {"csrf_token": valor(pagina, "csrf_token"), "ato": valor(pagina, "ato"),
                 "codigo_folha": codigo_da_folha(termo)}
        with mute_logger(*SILENCIO):
            return self.url_open(AREA + "/saida/%d/anexar" % termo.id, data=dados,
                                 files={"arquivo": self._foto((20, 90, 20))},
                                 allow_redirects=False)

    def _gerar(self, vinculo):
        resposta = self._postar(self._janela(vinculo), {"conferiu": "1"})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        return self.env["gz.contrato"].sudo().browse(numero)

    def _fazer_menor(self, vinculo, anos=10):
        vinculo.paciente_id.sudo().write({
            "data_nascimento": fabrica.nascimento_na_borda(self.unidade._gz_hoje(), anos)})


# ═══════════════════════════════════════════════════════════════════════════
# Q49 · Sair do convênio (assinado por ele)
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_integ", "gz_portal_recepcao")
class TestQ49SairPeloProprio(_Integ, HttpCase):

    def test_a_acao_so_na_linha_do_adulto(self):
        ficha = self._ficha()
        acoes = {p["id"]: [a["codigo"] for a in p["acoes"]] for p in ficha["pessoas"]}
        self.assertIn("sair_proprio", acoes[self.davi.id])
        self.assertNotIn("sair_proprio", acoes[self.lia.id], "criança não assina a própria saída")
        html = self._abrir(self.ficha_url)
        links = arvore(html).xpath('//a[@data-gz-acao="sair_proprio"]')
        self.assertEqual([a.get("href") for a in links], [self._janela(self.davi)])
        self.assertIn("Sair do convênio (assinado por ele)", links[0].text_content())

    def test_a_saida_assinada_por_ele_e_a_do_nucleo(self):
        texto = _texto(self._abrir(self._janela(self.davi)))
        # E5: as frases são as do motor (o nome inteiro; a palavra é "troca", decisão 15)
        for frase in ("O que vai acontecer", "Davi Pereira Dias sai da família de Carlos Pereira Dias",
                      "quem assina o termo de saída é Davi", "sem multa",
                      "sem gastar troca", "Carlos Pereira Dias é avisado",
                      "a mensalidade de Carlos Pereira Dias vai de"):
            self.assertIn(frase, texto)
        Contrato = self.env["gz.contrato"].sudo()
        antes = Contrato.search_count([("gz_rc_saida", "=", "exclusao")])
        # sem o "conferi o documento": recusa, nada nasce
        resposta = self._postar(self._janela(self.davi), {})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(any("documento com foto de Davi" in e for e in _erros(resposta.text)))
        self.assertEqual(Contrato.search_count([("gz_rc_saida", "=", "exclusao")]), antes)
        # com o "conferi": o termo da FR14, assinado por ELE (o contratante), para imprimir
        termo = self._gerar(self.davi)
        self.assertTrue(termo.gz_rc_pelo_proprio)
        self.assertFalse(termo.gz_rc_para_ser_titular)
        self.assertEqual(termo.dependente_vinculo_ids, self.davi)
        self.assertEqual(termo.vinculo_id, self.vinculo)
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         self.davi.paciente_id, "quem assina é o próprio dependente")
        self.assertEqual(termo.gz_rc_saida_motivo, "A pedido próprio (assinado pelo dependente)")
        self.assertFalse(termo.gz_rc_saida_multa)
        self.assertTrue(self.davi.ativo, "a saída vale quando ele assina")
        # a página do termo e a folha falam de QUEM assina (não do titular)
        pagina = self._abrir(AREA + "/saida/%d" % termo.id)
        self.assertTrue(arvore(pagina).xpath('//*[@data-gz-pelo-proprio]'))
        folha = _texto_pdf(self.env["gz.recepcao.saida"].sudo()._gz_folha(self.unidade, termo))
        self.assertIn("Dependente que pede a própria saída: Davi Pereira Dias", folha)
        # Q54 (correção 1): o pedido "peço a minha saída" está no TEXTO do termo (uma fonte só)
        self.assertIn("peço a minha saída do convênio, do grupo familiar de Carlos Pereira Dias",
                      " ".join(str(termo.corpo_renderizado or "").split()))
        self.assertIn("Assinatura de quem pede a própria saída", folha)
        # anexado o papel: a saída do núcleo — evento de exclusão, sem gastar vaga, titular avisado
        Registro = self.env["gz.clinica.registro.gestor"].sudo()
        registros = Registro.search_count([])
        anexou = self._anexar(termo)
        self.assertEqual(anexou.status_code, 303, anexou.text[-800:])
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo)
        self.assertTrue(self.lia.ativo and self.vinculo.ativo, "o contrato continua")
        saida = self.davi.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertEqual(len(saida), 1)
        self.assertTrue(saida.gz_sem_troca, "a família não escolheu: não gasta vaga")
        self.assertIn("a pedido próprio", saida.motivo)
        aviso = self.vinculo.paciente_id.sudo().message_ids.filtered(
            lambda m: "saiu da sua família" in (m.body or ""))
        self.assertTrue(aviso, "o titular é avisado")
        self.assertIn(self.vinculo.paciente_id, aviso[0].partner_ids)
        self.assertEqual(Registro.search_count([]), registros, "sem o gestor")
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "assinado")
        self.assertIn("assinada pelo dependente", termo.gz_rc_saida_resultado)
        notas = " ".join(str(b) for b in self.davi.paciente_id.sudo().message_ids.mapped("body"))
        self.assertIn("assinado pelo próprio dependente, Davi Pereira Dias", notas)
        # nenhum termo automático em nome do titular para esta saída
        self.assertEqual(Contrato.search_count([("dependente_vinculo_ids", "in", self.davi.ids),
                                                ("efeito", "=", "exclusao")]), 1)

    def test_crianca_recusada_pela_regra_do_nucleo(self):
        html = self._abrir(self._janela(self.lia))
        recusa = arvore(html).xpath('//*[@data-gz-recusa]')
        self.assertTrue(recusa)
        self.assertIn("Só adulto (18 anos ou mais", recusa[0].text_content())
        self.assertIn("assinar a própria saída", recusa[0].text_content())
        Contrato = self.env["gz.contrato"].sudo()
        antes = Contrato.search_count([("gz_rc_pelo_proprio", "=", True)])
        Familia = self.env["gz.recepcao.familia"].with_user(self.recep)
        resultado = Familia._gz_sair_proprio(
            Ator(self.recep, self.unidade, self.unidade), self.vinculo, self.lia, "1",
            secrets.token_urlsafe(24))
        self.assertFalse(resultado["ok"])
        self.assertIn("18 anos", resultado["erro"])
        self.assertEqual(Contrato.search_count([("gz_rc_pelo_proprio", "=", True)]), antes)

    def test_na_assinatura_confere_de_novo_que_e_adulto(self):
        """O papel só vira prova se a regra ainda vale: o cadastro corrigido para menor entre o
        termo e o papel recusa a conclusão (antes de assinar), e nada muda."""
        termo = self._gerar(self.davi)
        self._fazer_menor(self.davi, anos=16)
        self._anexar(termo)
        self.davi.invalidate_recordset()
        self.assertTrue(self.davi.ativo)
        termo.invalidate_recordset()
        self.assertNotEqual(termo.estado, "assinado")

    def test_a_marca_e_so_do_servidor(self):
        termo = self._gerar(self.davi)
        for contexto in ({}, {"gz_rc_vira_titular": True}):
            with self.assertRaises(UserError):
                termo.sudo().with_context(**contexto).write({"gz_rc_pelo_proprio": False})
        # só a marca do servidor grava
        termo.sudo().with_context(gz_rc_vira_titular=MARCA).write({"gz_rc_pelo_proprio": True})
        # rota: o titular e um id forjado → 404 neutro
        self.assertEqual(self.url_open(self._janela(self.vinculo)).status_code, 404)
        self.assertEqual(self.url_open(AREA + "/familia/%d/sair_proprio/999999999"
                                       % self.vinculo.id).status_code, 404)

    def test_cpf_do_dependente_na_busca_aponta_a_saida_dele_e_nao_o_gestor(self):
        Saida = self.env["gz.recepcao.saida"].sudo()
        achado = Saida._gz_buscar(self.unidade, "exclusao", DAVI_CPF)
        self.assertEqual(achado["erro_codigo"], "so_o_titular")
        self.assertEqual(achado["sair_url"], self._janela(self.davi))
        self.assertNotIn("separacao", str(achado))
        self.assertNotIn("gestor", achado["erro"])
        # a criança (menor) não tem a ação: só a ficha da família
        self._fazer_menor(self.davi)
        achado = Saida._gz_buscar(self.unidade, "exclusao", DAVI_CPF)
        self.assertEqual(achado["sair_url"], "")
        self.assertEqual(achado["familia_url"], self.ficha_url)
        self.assertNotIn("Sair do convênio", achado["erro"])


# ═══════════════════════════════════════════════════════════════════════════
# Q47 · só adulto vira titular: a recusa do núcleo na tela; óbito só com crianças
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_integ", "gz_portal_recepcao")
class TestQ47Balcao(_Integ, HttpCase):

    def _cartao_obito(self):
        return next(c for c in self._ficha()["cartoes_gestor"]
                    if c["codigo"] == "transferir_falecimento")

    def test_obito_so_com_criancas_aponta_cancelar_por_falecimento(self):
        self.assertNotIn("Cancelar por falecimento", self._cartao_obito()["frase"],
                         "com o Davi adulto, ele pode assumir")
        self._fazer_menor(self.davi)
        frase = self._cartao_obito()["frase"]
        self.assertIn("Nenhum dependente tem 18 anos", frase)
        self.assertIn("Cancelar por falecimento (sem multa)", frase)
        self.assertIn("Cancelar por falecimento (sem multa)", _texto(self._abrir(self.ficha_url)))

    def test_titular_falecido_sem_adulto_aponta_cancelar(self):
        self._fazer_menor(self.davi)
        self.vinculo.paciente_id.sudo().with_context(gz_falecimento=MARCA).write(
            {"falecido": True, "data_falecimento": self.unidade._gz_hoje()})
        self.assertIn("Cancelar por falecimento (sem multa)", self._ficha()["cartoes_aviso"])

    def test_virar_titular_a_recusa_e_a_do_nucleo(self):
        self.davi.paciente_id.sudo().write({"data_nascimento": False})
        html = self._abrir(AREA + "/familia/%d/virar_titular/%d" % (self.vinculo.id,
                                                                    self.davi.id))
        erros = " ".join(_erros(html))
        self.assertIn("sem a data de nascimento", erros)
        self.assertIn("ter o próprio contrato", erros)


# ═══════════════════════════════════════════════════════════════════════════
# Q50 · o prazo do motivo na janela do registro para o gestor
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_integ", "gz_portal_recepcao")
class TestQ50PrazoDoMotivo(_Integ, HttpCase):

    def test_saida_por_engano_um_dia_util_os_outros_dois(self):
        Registro = self.env["gz.clinica.registro.gestor"].sudo()
        um = data_escrita(Registro._gz_responder_ate(self.unidade, "saida_engano"))
        dois = data_escrita(Registro._gz_responder_ate(self.unidade, "cobranca"))
        self.assertNotEqual(um, dois)
        Familia = self.env["gz.recepcao.familia"].sudo()
        janela = Familia._gz_janela_gestor(self.unidade, titular=self.vinculo,
                                           motivo="saida_engano")
        self.assertEqual(janela["data_resposta"], um)
        prazos = {m["codigo"]: m["data_resposta"] for m in janela["motivos"]}
        self.assertEqual(prazos["saida_engano"], um)
        self.assertEqual(prazos["cobranca"], dois)
        # na tela: o motivo escolhido diz a data dele; cada motivo traz a sua
        html = self._abrir(self.ficha_url + "/gestor?motivo=saida_engano")
        self.assertIn("O gestor responde à pessoa até %s" % um, _texto(html))
        prazo = arvore(html).xpath('//*[@data-gz-prazo="cobranca"]')[0].text_content()
        self.assertIn(dois, prazo)
        # sem motivo escolhido, nenhuma data "de todos" (cada motivo tem a sua)
        janela = Familia._gz_janela_gestor(self.unidade, titular=self.vinculo)
        self.assertEqual(janela["data_resposta"], "")

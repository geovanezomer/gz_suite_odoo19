# -*- coding: utf-8 -*-
"""Obra 0811 · L4 — as telas de contrato (servidor): Contrato novo em 3 passos (D-V1, D-V9), o
"Contrato de dependentes" (a busca do titular → Editar), o parentesco que vem "Outro vínculo" e nunca bloqueia (dono, 12:53), a
Exclusão ou cancelamento (CD-V3; O9/Q49: CPF de dependente adulto → a saída assinada por ele), o Editar
com o e-mail só leitura (item 8/Q6), o Corrigir com o `slot_corrigir_contato` (O7) e o CEP pelo
servidor (item 4: a página não fala com o ViaCEP; sai a CSP própria do contrato).

Vermelho contra o main de antes do L4: o `/contrato/novo` tem `connect-src` com o ViaCEP, o título
"Contrato de Dependentes" e não tem passos; `/dependentes` não existe (404); o parentesco vem
"Filho(a)" escolhido e o vazio é recusado; a saída não oferece o gestor no CPF de dependente; o Corrigir não chama o slot.

Rodar: --test-tags /gz_portal_recepcao:TestVContratos
"""
from lxml import html as lxml_html

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, CSRF, arvore
from .comum_r3 import CPF, CPF_DIGITOS, DAVI_CPF, NOVO
from .comum_r4 import _R4

DEPENDENTES = AREA + "/dependentes"
SAIDA = AREA + "/saida"
CONTEUDO = '//main[@id="gz-conteudo"]'


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVContratos(_R4, HttpCase):

    def _pagina(self, caminho):
        resposta = self.url_open(caminho)
        self.assertEqual(resposta.status_code, 200, resposta.text[-800:])
        return resposta, arvore(resposta.text)

    # ── item 4 e D-V1/D-V9: o Contrato novo ───────────────────────────
    def test_contrato_novo_tres_passos_dv9_e_csp_sem_viacep(self):
        resposta, pagina = self._pagina(NOVO)
        csp = resposta.headers.get("Content-Security-Policy", "")
        self.assertIn("connect-src 'self';", csp)
        self.assertNotIn("viacep", csp)
        self.assertIn("camera=(self)", resposta.headers.get("Permissions-Policy", ""))
        self.assertIn("<title>Contrato novo", resposta.text)
        self.assertEqual(pagina.xpath(CONTEUDO + '//h1')[0].text_content().strip(), "Contrato novo")
        form = pagina.xpath('//form[@id="gz-contrato"]')[0]
        self.assertEqual(form.xpath('.//section[@data-gz-passo]/@id'),
                         ["gz-passo-1", "gz-passo-2", "gz-passo-3"])
        self.assertEqual(len(pagina.xpath(CONTEUDO + '//ol[contains(@class, "gz-passos")]'
                                                     '//a[@data-gz-ir-passo]')), 3)
        canais = " ".join(form.xpath('.//*[@data-gz-texto-canais]')[0].text_content().split())
        self.assertIn("O termo vai pelo WhatsApp e o mesmo código vai também pelo e-mail.", canais)
        # BF-01/BF-02: o 1º submit do formulário é o envio (Enter não aciona "Voltar")
        primeiro = form.xpath('.//button[not(@type) or @type="submit"]')[0]
        self.assertEqual(primeiro.get("data-gz-enviar"), "1")
        self.assertEqual(" ".join(primeiro.text_content().split()), "Enviar pelo WhatsApp e e-mail")
        self.assertNotIn("Continuar", form.xpath('.//section[@id="gz-passo-3"]')[0].text_content())
        # o CEP: o botão "Buscar" (só com JS) e nenhuma menção ao ViaCEP na página
        self.assertTrue(form.xpath('.//button[@data-gz-cep]'))
        self.assertNotIn("viacep", resposta.text.lower())

    # ── dono (12:53): o parentesco aparece, vem "Outro vínculo" e nunca bloqueia ─
    def test_parentesco_vem_outro_e_nao_bloqueia(self):
        _r, pagina = self._pagina(NOVO)
        selects = pagina.xpath('//select[@name="dep_parentesco"]')
        self.assertTrue(selects)
        for select in selects:
            self.assertFalse(select.get("required"))
            self.assertEqual(len(select.xpath("./option")), 8, "as opções da seleção que já existe")
            self.assertEqual(select.xpath("./option[@selected]/@value"), ["outro"])
        # sem parentesco no envio: grava "outro"; com a escolha: grava o escolhido
        resposta = self._enviar(self._dados(dep_parentesco=["", "neto"]))
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        linhas = {l.nome: l.parentesco for l in self._pedido().dependente_ids}
        self.assertEqual(linhas, {"Lia Pereira Dias": "outro", "Davi Pereira Dias": "neto"})

    def test_parentesco_na_inclusao_do_editar(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        novos = [{"nome": "Ana Clara Pereira Dias", "data_nascimento": "2020-01-15", "cpf": "",
                  "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado", "parentesco": ""},
                 {"nome": "Bento Pereira Dias", "data_nascimento": "2021-02-20", "cpf": "",
                  "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado",
                  "parentesco": "neto"},
                 # o bloco vazio do <noscript> (só o "Outro" que já vem escolhido) não conta
                 {"nome": "", "data_nascimento": "", "cpf": "", "nome_mae": "", "nome_pai": "",
                  "parentesco": "outro"}]
        _h, revisao, confirmacao = self._editar(vinculo, novos=novos)
        self.assertIsNotNone(confirmacao, revisao.text[-1500:])
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-800:])
        linhas = {l.nome: l.parentesco for l in self._pedido_do_vinculo(vinculo).dependente_ids}
        self.assertEqual(linhas, {"Ana Clara Pereira Dias": "outro", "Bento Pereira Dias": "neto"})

    # ── D-V1: o Contrato de dependentes (a busca do titular) ─────────
    def test_dependentes_busca_leva_ao_editar(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _r, pagina = self._pagina(DEPENDENTES)
        self.assertEqual(pagina.xpath(CONTEUDO + '//h1')[0].text_content().strip(),
                         "Contrato de dependentes")
        self.assertTrue(pagina.xpath('//form[@action="%s"][@method="post"]//input[@name="q"]'
                                     % DEPENDENTES))
        # o menu aponta para cá e marca a tela
        self.assertEqual(pagina.xpath('//nav[@id="gz-menu"]//a[@aria-current="page"]/@href'),
                         [DEPENDENTES])
        Log = self.env["gz.recepcao.log"].sudo()
        antes = Log.search_count([("ato", "=", "buscou")])
        csrf = CSRF.search(self.url_open(DEPENDENTES).text).group(1)
        # OP (dono, 25/11): o "Contrato de dependentes" é a busca de CONTRATOS — o CPF do titular
        # NÃO abre direto o Editar (o objetivo é achar o contrato para baixar ou enviar); a linha
        # tem o "Editar contrato" que leva à ficha da família (o CPF não vai para a URL)
        resposta = self.url_open(DEPENDENTES, data={"csrf_token": csrf, "q": CPF},
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 200, resposta.text[-800:])
        self.assertNotIn(CPF_DIGITOS, resposta.url)
        ficha = "/recepcao/contratos/familia/%d" % vinculo.id
        self.assertIn(ficha, arvore(resposta.text).xpath(
            '//a[normalize-space()="Editar contrato"]/@href'))
        # por nome: a mesma linha
        resposta = self.url_open(DEPENDENTES, data={"csrf_token": csrf, "q": "Carlos Pereira"})
        lista = arvore(resposta.text)
        self.assertIn(ficha, lista.xpath('//a[normalize-space()="Editar contrato"]/@href'))
        # o MESMO registro da busca da área (sem registro novo)
        self.assertEqual(Log.search_count([("ato", "=", "buscou")]), antes + 2)
        curto = self.url_open(DEPENDENTES, data={"csrf_token": csrf, "q": "ab"})
        self.assertIn("Digite pelo menos 3 letras", curto.text)
        self.assertEqual(Log.search_count([("ato", "=", "buscou")]), antes + 2)

    def test_dependentes_tem_a_porta(self):
        self.opener.cookies.clear()
        self.assertNotEqual(self.url_open(DEPENDENTES, allow_redirects=False).status_code, 200)

    # ── item 8/Q6: o Editar com o e-mail só leitura ──────────────────
    def test_editar_email_so_leitura_e_slots(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        resposta, pagina = self._pagina(AREA + "/editar/%d" % vinculo.id)
        form = pagina.xpath('//form[@id="gz-editar"]')[0]
        self.assertFalse(form.xpath('.//*[@name="email" or @name="sem_email"]'))
        texto = " ".join(form.text_content().split())
        self.assertIn("carlos@example.com", texto)
        self.assertIn("Para trocar, use Atualizar contato.", texto)
        self.assertIn("/recepcao/contratos/editar/%d/contato" % vinculo.id, resposta.text)
        # OP (25/11): o formulário sem recorte se chama "Editar contrato"
        self.assertEqual(pagina.xpath(CONTEUDO + '//h1')[0].text_content().strip(),
                         "Editar contrato")
        self.assertNotIn("viacep", resposta.headers.get("Content-Security-Policy", ""))
        self.assertFalse(form.xpath('.//button[@name="etapa"][@value="confirmar"]'))

    # ── O7: o Corrigir chama o slot do contato ───────────────────────
    def test_corrigir_chama_o_slot_do_contato(self):
        self.assertEqual(self._enviar().status_code, 303)
        pedido = self._pedido()
        _r, pagina = self._pagina(AREA + "/pedido/%d/corrigir" % pedido.id)
        form = pagina.xpath('//form[@id="gz-corrigir"]')[0]
        self.assertTrue(form.xpath('.//input[@name="celular"]') and form.xpath('.//input[@name="email"]'),
                        "pedido não assinado: o celular e o e-mail se corrigem aqui (O7)")
        trava = " ".join(" ".join(t.text_content().split()) for t in form.xpath('.//*[contains(@class, "gz-trava")]'))
        self.assertIn("CPF do titular", trava)
        self.assertNotIn("celular", trava.lower())

    # ── CD-V3 e O9: a Exclusão ou cancelamento ───────────────────────
    def test_saida_tres_cartoes_e_dependente_vai_ao_gestor(self):
        self._contrato_aprovado()
        # OP (25/11): o /saida sem pessoa vai ao "Alterar dependentes ou editar contrato"; a tela
        # de escolha continua para o cartão do cadastro antigo sem CPF (`?tipo=`)
        _r, pagina = self._pagina(SAIDA + "?tipo=exclusao")
        cartoes = [" ".join(c.xpath('.//*[@class="gz-opcao-tit"]')[0].text_content().split())
                   for c in pagina.xpath(CONTEUDO + '//*[contains(@class, "gz-opcao-cartao")]')]
        self.assertEqual(cartoes, ["Tirar dependente", "Cancelar o contrato",  # O4A: glossário
                                   "Anotar pedido de cancelamento (telefone ou WhatsApp)"])
        self.assertNotIn("Quem pede a saída", pagina.text_content())
        html = self.url_open(SAIDA).text
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA, data={"csrf_token": CSRF.search(html).group(1),
                                                  "etapa": "buscar", "tipo": "exclusao",
                                                  "cpf": DAVI_CPF})
        pagina = arvore(resposta.text)
        self.assertIn("Este CPF é de um dependente", resposta.text)
        # obra 0512 (Q49): o dependente adulto assina a própria saída (não vai ao gestor)
        self.assertTrue(pagina.xpath('//*[@data-gz-dependente-pediu]//a[@data-gz-acao="sair_proprio"]'))
        self.assertFalse(pagina.xpath('//*[@data-gz-motivo-gestor="separacao"]'))
        # e o CPF do titular NÃO mostra o bloco
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA, data={"csrf_token": CSRF.search(html).group(1),
                                                  "etapa": "buscar", "tipo": "exclusao",
                                                  "cpf": CPF_DIGITOS})
        pagina = arvore(resposta.text)
        self.assertFalse(pagina.xpath('//*[@data-gz-dependente-pediu]'))
        # BF-01: o 1º submit do passo 2 não é o "Voltar"
        # REAUD-1 (C3): no "Tirar dependente", o passo 2 começa por "Ver o que vai acontecer"
        form = pagina.xpath('//form[.//input[@name="etapa"] or .//button[@name="etapa"][@value="salvar"] or .//button[@name="etapa"][@value="previa"]]')[-1]
        primeiro = form.xpath('.//button[not(@type) or @type="submit"]')[0]
        self.assertNotEqual(primeiro.get("value"), "voltar")

    def test_templates_das_telas_sem_estilo_nem_script_em_linha(self):
        View = self.env["ir.ui.view"].sudo()
        for chave in ("contrato_form", "contrato_dependente", "contrato_acompanhar",
                      "contrato_avisos", "corrigir_form", "corrigir_confirmar", "antes_depois",
                      "devolver", "dependentes_busca", "editar_form", "editar_confirmar", "saida",
                      "saida_termo", "cancelamento_form", "cancelamento_confirmar",
                      "cancelamento_registrado"):
            arch = View.search([("key", "=", "gz_portal_recepcao.%s" % chave)]).arch_db
            self.assertTrue(arch, chave)
            raiz = lxml_html.fromstring(arch)
            for elemento in raiz.iter():
                if not isinstance(elemento.tag, str):
                    continue
                self.assertNotIn(elemento.tag, ("style", "script"), chave)
                for atributo in elemento.attrib:
                    self.assertFalse(atributo == "style" or atributo.startswith("on"),
                                     "%s: %s" % (chave, atributo))

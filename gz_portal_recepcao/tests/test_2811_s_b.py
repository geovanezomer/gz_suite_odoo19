# -*- coding: utf-8 -*-
"""Obra 2811 "simplificar sem perder", frente B (o balcão).

* F2.1 — as tarefas do GESTOR que o balcão agenda (a multa do cancelamento, a desistência, os
  papéis da semana, o "Não fui eu", o aditivo com e-mail da 0811) nascem no tipo "Gestão de
  contratos" (`TIPO_GESTOR`) e caem na caixa "Para o gestor"; a migração troca o tipo das abertas
  de antes (idempotente; não toca na feita nem em outro assunto);
* F3.3 — "Imprimir e anexar o termo assinado" é UM bloco QWeb (`bloco_papel`), com o código da
  folha dentro, no lugar das três cópias; o `pre-` apaga as duas views de xpath antigas;
* Q9 — a busca do topo e o "/alterar" por CPF ou UC que acham UMA família só vão direto à ficha
  ("O que a pessoa quer fazer?"); por nome, a lista; o "Contrato de dependentes" não redireciona.

F2.4, F3.4 e F3.5 têm o teste nos arquivos de cada tela (`test_o2b_transferir_balcao`,
`test_o4a_porta`, `test_0811_familia`).

Vermelho contra o s_base (168f507): as tarefas no tipo "A fazer", três cópias do formulário do papel,
a busca por CPF sempre na lista, `migracao_2811` e `pre-bloco_papel` inexistentes.

Rodar: --test-tags gz_s_b
"""
import importlib.util
import pathlib
import re
from unittest.mock import patch

from lxml import etree

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, CSRF, arvore, campos, valor
from .comum_r3 import CPF, CPF_DIGITOS, DAVI_CPF
from .comum_r4 import _R4

MODULO = pathlib.Path(__file__).resolve().parents[1]
FORM_REGISTRAR = '//form[.//button[@name="etapa"][@value="registrar"]]'


def _migracao(nome):
    """O script de `migrations/<a próxima versão>/<nome>.py` (o coordenador renomeia a pasta)."""
    arquivos = sorted(MODULO.glob("migrations/*/%s.py" % nome))
    if not arquivos:
        raise AssertionError("sem a migração %s" % nome)
    especificacao = importlib.util.spec_from_file_location("gz_rc_%s" % nome.replace("-", "_"),
                                                           arquivos[-1])
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


class _SB(_R4):

    def setUp(self):
        super().setUp()
        self.tipo = self.env.ref(TIPO_GESTOR)
        self.todo = self.env.ref("mail.mail_activity_data_todo")

    def _do_gestor(self, registro, trecho):
        tarefa = registro.sudo().activity_ids.filtered(
            lambda a: a.user_id == self.gestor and trecho in (a.summary or ""))
        self.assertEqual(len(tarefa), 1, "a tarefa ao gestor (%s)" % trecho)
        return tarefa


# ═══════════════════════════════════════════════════════════════════════════
# F2.1 — as tarefas do gestor no tipo da caixa
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_s_b", "gz_portal_recepcao")
class TestSbTarefasDoGestor(_SB, HttpCase):

    def test_catraca_nenhuma_tarefa_do_balcao_no_tipo_a_fazer(self):
        """Toda `activity_schedule` do balcão é tarefa do gestor (os responsáveis da unidade): o
        tipo genérico não volta ao código (a caixa "Para o gestor" filtra pelo tipo)."""
        achados = []
        for arquivo in sorted((MODULO / "models").glob("*.py")) + sorted(
                (MODULO / "controllers").glob("*.py")) + sorted((MODULO / "wizard").glob("*.py")):
            fonte = arquivo.read_text()
            if arquivo.name == "migracao_2811.py":
                continue   # a migração lê o tipo antigo para trocá-lo
            if "mail_activity_data_todo" in fonte:
                achados.append(arquivo.name)
            for chamada in re.findall(r"activity_schedule\(\s*([^,\s)]+)", fonte):
                if chamada != "TIPO_GESTOR":
                    achados.append("%s: %s" % (arquivo.name, chamada))
        self.assertEqual(achados, [])

    def test_multa_do_cancelamento_no_tipo_do_gestor(self):
        termo = self._contrato_aprovado()._gz_termos()[:1].sudo()
        self.assertTrue(termo)
        termo._gz_rc_multa_avisar_gestor()
        tarefa = self._do_gestor(termo, "Conferir a multa do cancelamento")
        self.assertEqual(tarefa.activity_type_id, self.tipo)

    def test_desistencia_no_tipo_do_gestor(self):
        self._contrato_aprovado()
        caminho = AREA + "/cancelamento"
        html = self.url_open(caminho).text
        dados = {"cpf": CPF, "canal": "telefone", "atendeu": "", "data": "", "hora": "",
                 "etapa": "revisar", "csrf_token": CSRF.search(html).group(1)}
        with mute_logger(*SILENCIO):
            revisao = self.url_open(caminho, data=dados)
            self.url_open(caminho, data=dict(campos(revisao.text, FORM_REGISTRAR),
                                             etapa="registrar"))
        registro = self.env["gz.recepcao.desistencia"].sudo().search(
            [("empresa_id", "=", self.unidade.id)])
        self.assertEqual(len(registro), 1)
        tarefa = self._do_gestor(registro, "Desistência nos 7 dias")
        self.assertEqual(tarefa.activity_type_id, self.tipo)

    def test_papeis_da_semana_no_tipo_do_gestor(self):
        termo = self._contrato_aprovado()._gz_termos()[:1].sudo()
        Contrato = self.env["gz.contrato"].sudo()
        with patch.object(type(Contrato), "_gz_rc_papeis_da_semana",
                          lambda self, unidade, inicio, fim: termo):
            self.assertTrue(Contrato._cron_gz_rc_papeis_semana(forcar=True))
        tarefa = self._do_gestor(self.unidade.partner_id, "Conferir os papéis anexados")
        self.assertEqual(tarefa.activity_type_id, self.tipo)

    def test_nao_fui_eu_no_tipo_do_gestor(self):
        pedido = self._cadastro_assinado()
        pagina = AREA + "/pedido/%d" % pedido.id
        _html, csrf, ato, _versao = self._form(pagina)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(pagina + "/nao_fui_eu", data={"csrf_token": csrf, "ato": ato},
                                     allow_redirects=False)
        self.assertIn("aviso=bloqueado", resposta.headers.get("Location", ""), resposta.text[-800:])
        tarefa = self._do_gestor(pedido, "Não fui eu")
        self.assertEqual(tarefa.activity_type_id, self.tipo)

    def test_migracao_troca_so_as_abertas_dos_assuntos_do_gestor(self):
        from ..models.migracao_2811 import tarefas_para_o_gestor   # (no s_base: não existe)
        termo = self._contrato_aprovado()._gz_termos()[:1].sudo()
        Atividade = self.env["mail.activity"].sudo()

        def velha(resumo, registro=termo):
            return registro.activity_schedule("mail.mail_activity_data_todo", summary=resumo,
                                              user_id=self.gestor.id)
        multa = velha("Conferir a multa do cancelamento %s" % termo.name)
        papeis = velha("Conferir os papéis anexados nesta semana (3)", self.unidade.partner_id)
        feita = velha("Conferir a multa do cancelamento antiga")
        feita.action_feedback(feedback="feito")   # a feita fica arquivada (Odoo 19)
        outra = velha("Ligar para o fornecedor")
        trocadas = tarefas_para_o_gestor(self.env)
        self.assertEqual(sum(trocadas.values()), 2, trocadas)
        self.assertEqual(multa.activity_type_id, self.tipo)
        self.assertEqual(papeis.activity_type_id, self.tipo)
        self.assertEqual(outra.activity_type_id, self.todo, "outro assunto não muda")
        feita = Atividade.with_context(active_test=False).browse(feita.id)
        self.assertEqual(feita.activity_type_id, self.todo, "a feita fica como estava")
        # idempotente: de novo, nada
        self.assertEqual(sum(tarefas_para_o_gestor(self.env).values()), 0)
        # o script da migração chama a mesma rotina (e não roda na instalação nova)
        script = _migracao("post-tipo_gestor")
        script.migrate(self.env.cr, None)
        script.migrate(self.env.cr, "19.0.6.34.0")


# ═══════════════════════════════════════════════════════════════════════════
# F3.3 — um bloco só para "Imprimir e anexar o termo assinado"
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_s_b", "gz_portal_recepcao")
class TestSbBlocoPapel(_SB, HttpCase):

    def test_um_formulario_de_papel_nos_templates(self):
        """O formulário do papel (o `gz-anexar-papel`) existe UMA vez, no `bloco_papel`; as três
        telas o chamam; nenhum xpath procura mais os campos dele."""
        formularios, chamadas, xpaths = [], [], []
        for arquivo in sorted((MODULO / "views").glob("*.xml")):
            raiz = etree.fromstring(arquivo.read_bytes(), etree.XMLParser(remove_comments=True))
            formularios += ["%s:%s" % (arquivo.name, f.getparent().get("id") or "")
                            for f in raiz.xpath('//form[contains(@class, "gz-anexar-papel")]')]
            chamadas += raiz.xpath('//t[@t-call="gz_portal_recepcao.bloco_papel"]')
            xpaths += [x.get("expr") for x in raiz.xpath("//xpath")
                       if "-arquivo" in (x.get("expr") or "")]
        self.assertEqual(formularios, ["telas_r2.xml:bloco_papel"])
        self.assertEqual(len(chamadas), 3, "contrato em papel, Plano B e termo de saída")
        self.assertEqual(xpaths, [])
        Data = self.env["ir.model.data"].sudo()
        for nome in ("saida_termo_o4b", "contrato_acompanhar_o4b"):
            self.assertFalse(Data.search([("module", "=", "gz_portal_recepcao"),
                                          ("name", "=", nome)]), nome)

    def test_bloco_desenha_o_formulario_inteiro(self):
        html = self.env["ir.qweb"]._render("gz_portal_recepcao.bloco_papel", {
            "url_imprimir": "/x/pdf", "abrir": True, "url_anexar": "/x/anexar",
            "campo_id": "gz-teste", "rotulo": "Termo assinado (foto ou PDF)",
            "botao": "Anexar termo assinado e concluir", "codigo_ajuda": "Ajuda do código.",
            "csrf": "tok", "novo_ato": lambda: "ATO1"})
        pagina = arvore(str(html))
        link = pagina.xpath('//a[@data-gz-imprimir-papel="1"]')[0]
        self.assertEqual((link.get("href"), link.get("data-gz-abrir")), ("/x/pdf", "1"))
        form = pagina.xpath("//form")[0]
        self.assertEqual((form.get("action"), form.get("enctype")),
                         ("/x/anexar", "multipart/form-data"))
        self.assertEqual(valor(pagina, "csrf_token"), "tok")
        self.assertEqual(valor(pagina, "ato"), "ATO1")
        arquivo = pagina.xpath('//input[@id="gz-teste-arquivo"]')[0]
        self.assertEqual((arquivo.get("name"), arquivo.get("capture")), ("arquivo", "environment"))
        codigo = pagina.xpath('//input[@id="gz-teste-codigo"]')[0]
        self.assertEqual(codigo.get("name"), "codigo_folha")
        self.assertEqual(codigo.get("aria-describedby"), "gz-teste-codigo-ajuda")
        self.assertEqual(pagina.xpath('//label[@for="gz-teste-arquivo"]/text()'),
                         ["Termo assinado (foto ou PDF)"])
        self.assertIn("Anexar termo assinado e concluir",
                      pagina.xpath("//button")[0].text_content())

    def test_pre_migracao_apaga_as_views_antigas_e_e_idempotente(self):
        View = self.env["ir.ui.view"].sudo()
        for nome in ("saida_termo_o4b", "contrato_acompanhar_o4b"):
            view = View.create({"name": nome, "type": "qweb", "key": "gz_teste.%s" % nome,
                                "arch": "<t t-name='gz_teste.%s'><div/></t>" % nome})
            self.env["ir.model.data"].sudo().create({
                "module": "gz_portal_recepcao", "name": nome, "model": "ir.ui.view",
                "res_id": view.id})
        script = _migracao("pre-bloco_papel")
        script.migrate(self.env.cr, "19.0.6.34.0")
        self.env.invalidate_all()
        self.assertFalse(View.search([("key", "like", "gz_teste.%")]))
        self.assertFalse(self.env["ir.model.data"].sudo().search([
            ("module", "=", "gz_portal_recepcao"),
            ("name", "in", ("saida_termo_o4b", "contrato_acompanhar_o4b"))]))
        script.migrate(self.env.cr, "19.0.6.34.0")   # de novo: nada (sem erro)


# ═══════════════════════════════════════════════════════════════════════════
# Q9 — CPF ou UC de uma família só vai direto à ficha
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_s_b", "gz_portal_recepcao")
class TestSbBuscaDireto(_SB, HttpCase):

    def setUp(self):
        super().setUp()
        self.vinculo = self._contrato_aprovado().titular_vinculo_id
        familia = self._familia(self.vinculo)
        self.davi = familia.filtered(lambda v: v.paciente_id.name == "Davi Pereira Dias")
        self.ficha = AREA + "/familia/%d" % self.vinculo.id

    def _buscar(self, caminho, q, origem=AREA):
        html = self.url_open(origem).text
        with mute_logger(*SILENCIO):
            return self.url_open(caminho, data={"csrf_token": CSRF.search(html).group(1), "q": q},
                                 allow_redirects=False)

    def test_cpf_do_titular_vai_direto_a_ficha(self):
        for caminho in (AREA + "/buscar", AREA + "/alterar"):
            resposta = self._buscar(caminho, CPF_DIGITOS)
            self.assertEqual(resposta.status_code, 303, caminho)
            self.assertTrue(resposta.headers["Location"].endswith(self.ficha),
                            resposta.headers["Location"])
        # a busca continua registrada ("buscou"), como antes
        self.assertTrue(self.env["gz.recepcao.log"].sudo().search_count(
            [("usuario_id", "=", self.recep.id), ("ato", "=", "buscou")]))
        self.assertEqual(self.url_open(self.ficha).status_code, 200)

    def test_cpf_do_dependente_vai_a_ficha_com_ele_em_destaque(self):
        resposta = self._buscar(AREA + "/buscar", DAVI_CPF)
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(resposta.headers["Location"].endswith(
            "%s?pessoa=%d" % (self.ficha, self.davi.id)), resposta.headers["Location"])

    def test_uc_de_uma_familia_vai_direto_a_ficha(self):
        uc = self.vinculo.numero_identificacao
        self.assertTrue(uc)
        resposta = self._buscar(AREA + "/buscar", uc)
        self.assertEqual(resposta.status_code, 303, resposta.text[-600:])
        self.assertIn(self.ficha, resposta.headers["Location"])

    def test_nome_e_contrato_de_dependentes_continuam_na_lista(self):
        resposta = self._buscar(AREA + "/buscar", "Carlos Pereira")
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(self.ficha, resposta.text)
        resposta = self._buscar(AREA + "/alterar", "Carlos Pereira")
        self.assertEqual(resposta.status_code, 200)
        # o "Contrato de dependentes" acha o contrato (a linha dos Concluídos), não abre a ficha
        resposta = self._buscar(AREA + "/dependentes", CPF_DIGITOS)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Editar contrato", resposta.text)
        self.assertIn("Contratos encontrados", resposta.text)

    def test_regra_da_familia_unica(self):
        Consulta = self.env["gz.recepcao.consulta"]
        um = {"editar": self.ficha, "pedido_id": False}
        dep = {"editar": "%s?pessoa=%d" % (self.ficha, self.davi.id), "pedido_id": False}
        outra = {"editar": AREA + "/familia/999", "pedido_id": False}
        self.assertEqual(Consulta._gz_busca_uma_familia(
            {"tipo": "cpf", "resultados": [dep], "mais": False}), dep["editar"])
        self.assertEqual(Consulta._gz_busca_uma_familia(
            {"tipo": "uc", "resultados": [um, dep], "mais": False}), self.ficha)
        for busca in ({"tipo": "nome", "resultados": [um], "mais": False},
                      {"tipo": "cpf", "resultados": [um, outra], "mais": False},
                      {"tipo": "cpf", "resultados": [um], "mais": True},
                      {"tipo": "cpf", "resultados": [um, {"editar": "", "pedido_id": 7}],
                       "mais": False},
                      {"tipo": "cpf", "resultados": [], "mais": False},
                      {"tipo": "curto", "resultados": [], "mais": False}, None):
            self.assertEqual(Consulta._gz_busca_uma_familia(busca), "", busca)
